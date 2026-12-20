//! Offline prediction only. The optional native search never connects to BeamNG.
use std::io::{self, Read};
use std::ops::{Add, Div, Mul, Sub};

const G: f64 = 9.81;
const MAXIMUM: f64 = 50.0; // m/s at the observed fifth-gear limit
const STEP: f64 = 1.65; // m between longitudinal updates
const LIMITS: [f64; 6] = [0., 0., 9.5, 14.48, 20.07, 23.89]; // m/s on deceleration
const UP: [f64; 6] = [0., 15.4, 21.35, 29.45, 39.58, 60.]; // m/s on acceleration

#[derive(Clone, Copy, Default, Debug)]
struct V(f64, f64);
impl Add for V {
    type Output = Self;
    fn add(self, b: Self) -> Self {
        V(self.0 + b.0, self.1 + b.1)
    }
}
impl Sub for V {
    type Output = Self;
    fn sub(self, b: Self) -> Self {
        V(self.0 - b.0, self.1 - b.1)
    }
}
impl Mul<f64> for V {
    type Output = Self;
    fn mul(self, a: f64) -> Self {
        V(self.0 * a, self.1 * a)
    }
}
impl Div<f64> for V {
    type Output = Self;
    fn div(self, a: f64) -> Self {
        self * (1.0 / a)
    }
}
impl V {
    fn dot(self, b: Self) -> f64 {
        self.0 * b.0 + self.1 * b.1
    }
    fn cross(self, b: Self) -> f64 {
        self.0 * b.1 - self.1 * b.0
    }
    fn left(self) -> Self {
        V(-self.1, self.0)
    }
    fn len(self) -> f64 {
        self.dot(self).sqrt()
    }
    fn unit(self) -> Self {
        self / self.len().max(1e-8)
    }
}

#[derive(Clone, Copy, Debug)]
struct Knot {
    xy: V,
    z: f64,       // m, interpolated from the source line
    bound: f64,   // m, estimated split threshold on approach
    station: f64, // position in the input array, interpolated when subdividing
}
impl Knot {
    fn dist(self, next: Knot) -> f64 {
        let d = next.xy - self.xy;
        (d.dot(d) + (next.z - self.z).powi(2)).sqrt()
    }
}

#[derive(Clone, Copy)]
struct Params {
    pre: usize,    // whole-loop bending iterations
    post: usize,   // after estimated splits
    radius: f64,   // m maximum normal displacement
    split: f64,    // multiplier on estimated threshold
    spread: f64,   // m of curvature averaging
    preview: f64,  // fraction of longer turn stencil
    friction: f64, // g in speed plan
    power: f64,    // factor on available acceleration
    response: f64, // fractional speed error with full requested acceleration
    delay: f64,    // s for a rising speed reference
    lag: f64,      // s for a falling speed reference
    brake: f64,    // maximum braking deceleration in g
    drag: f64,     // fraction of drive lost at high lateral demand
    shift: f64,    // s equivalent interrupted acceleration per upshift
    look: f64,     // m ahead on the planned speed curve
}
impl Params {
    fn from(v: &[f64]) -> Self {
        Self {
            pre: v[0] as usize,
            post: v[1] as usize,
            radius: v[2],
            split: v[3],
            spread: v[4],
            preview: v[5],
            friction: v[6],
            power: v[7],
            response: v[8],
            delay: v[9],
            lag: v[10],
            brake: v[11],
            drag: v[12],
            shift: v[13],
            look: v[14],
        }
    }
}

fn normals(points: &[Knot]) -> Vec<V> {
    let n = points.len();
    (0..n)
        .map(|i| {
            let p = points[i].xy;
            ((p - points[(i + n - 1) % n].xy).unit() + (points[(i + 1) % n].xy - p).unit())
                .unit()
                .left()
        })
        .collect()
}

// The gradient of a cubic cost in the change of direction points toward gentler bends.
fn bend(points: &mut [Knot], count: usize, radius: f64) {
    if count == 0 {
        return;
    }
    let n = points.len();
    let orig = points.to_vec();
    let normal = normals(points);
    let mut direction = vec![V::default(); n];
    let mut stress = direction.clone();
    let mut shift = vec![0.0; n];
    let mut last = vec![0.0; n];
    for _ in 0..count {
        for i in 0..n {
            direction[i] = (points[(i + 1) % n].xy - points[i].xy).unit();
        }
        for i in 0..n {
            let jump = direction[i] - direction[(i + n - 1) % n];
            stress[i] = jump * jump.len();
        }
        for i in 0..n {
            let f = stress[i] * 2.0 - stress[(i + n - 1) % n] - stress[(i + 1) % n];
            let mut d = normal[i].dot(f).clamp(-0.1, 0.1);
            if d * last[i] < 0.0 {
                d = 0.0;
            }
            shift[i] = (shift[i] + d).clamp(-radius, radius);
            last[i] = d;
            points[i].xy = orig[i].xy + normal[i] * shift[i];
        }
    }
}

fn plan_points(points: &[Knot], p: Params) -> Vec<Knot> {
    let mut v = points.to_vec();
    bend(&mut v, p.pre, p.radius);
    let mut more = Vec::with_capacity(v.len() + 32);
    for (i, &a) in v.iter().enumerate() {
        let b = v[(i + 1) % v.len()];
        more.push(a);
        if a.dist(b) > a.bound * p.split {
            more.push(Knot {
                xy: (a.xy + b.xy) * 0.5,
                z: (a.z + b.z) * 0.5,
                bound: a.bound,
                station: a.station + 0.5,
            });
        }
    }
    bend(&mut more, p.post, p.radius * 0.28571428571428575);
    more
}

fn curvature(a: V, b: V, c: V) -> f64 {
    let x = b - a;
    let y = c - b;
    2.0 * x.cross(y) / (x.len() * y.len() * (c - a).len()).max(1e-12)
}

fn turns(path: &[Knot], lengths: &[f64], p: Params) -> Vec<f64> {
    let n = path.len();
    let mut c = Vec::with_capacity(n);
    for i in 0..n {
        let a = path[(i + n - 1) % n].xy;
        let b = path[i].xy;
        let k = curvature(a, b, path[(i + 1) % n].xy);
        let q = curvature(a, b, path[(i + 2) % n].xy);
        c.push(if k.abs() <= q.abs() {
            k
        } else {
            k + (q - k) * p.preview
        });
    }
    if p.spread > 0.0 {
        let samples = c.clone();
        let sigma = p.spread * p.spread;
        for i in 0..n {
            let prev = (i + n - 1) % n;
            let a = sigma / (sigma + lengths[prev].powi(2));
            let b = sigma / (sigma + lengths[i].powi(2));
            c[i] = (samples[i] + a * samples[prev] + b * samples[(i + 1) % n]) / (1.0 + a + b);
        }
    }
    c
}

fn available(vv: f64, k: f64, a: f64) -> f64 {
    (a * a - (vv * k).powi(2)).max(0.0).sqrt()
}

fn braking(k: &[f64], ds: &[f64], p: Params) -> Vec<f64> {
    let n = k.len();
    let a = p.friction * G;
    let mut speed: Vec<f64> = k
        .iter()
        .map(|x| (a / x.abs().max(1e-10)).min(70. * 70.))
        .collect();
    let start = (0..n)
        .min_by(|&i, &j| speed[i].total_cmp(&speed[j]))
        .unwrap();
    for shift in 1..n {
        let i = (start + n - shift) % n;
        let j = (i + 1) % n;
        let end = speed[j];
        if speed[i] > end {
            let delta = 2.0 * ds[i];
            let first = end + delta * available(end, k[j], a);
            let second = end + delta * available(first, k[i], a);
            let last = if second < first {
                end + delta * available(second, k[i], a)
            } else {
                first
            };
            speed[i] = speed[i].min(first.min(last));
        }
    }
    for v in &mut speed {
        *v = v.sqrt();
    }
    speed
}

#[derive(Clone)]
struct Engine([[f64; 61]; 6]);

struct Output {
    elapsed: f64,
    count: usize,
    trace: Vec<(f64, f64, f64, f64)>, // time, speed, planned speed, turn
}

// Advance speed and clock in distance coordinates, cutting drive for upshifts.
fn forecast(points: &[Knot], engine: &Engine, p: Params, record: bool) -> Output {
    let path = plan_points(points, p);
    let n = path.len();
    let ds: Vec<f64> = (0..n).map(|i| path[i].dist(path[(i + 1) % n])).collect();
    let k = turns(&path, &ds, p);
    let target = braking(&k, &ds, p);
    let mut trace = Vec::with_capacity(if record { points.len() } else { 0 });
    let mut time = 0.0;
    let mut v = MAXIMUM;
    let mut gear = 5;
    let mut cut: f64 = 0.0;
    let mut requested = MAXIMUM;
    let mut driver = 0.0;
    // A short running lead-in lets the speed smoother react to the end of the circuit.
    for index in 0..n + 8 {
        let i = (index + n - 8) % n;
        let j = (i + 1) % n;
        if index == 8 {
            time = 0.0;
        }
        if index >= 8 && record && path[i].station.fract() == 0.0 {
            trace.push((time, v, target[i], k[i]));
        }
        let count = (ds[i] / STEP).ceil() as usize;
        let step = ds[i] / count as f64;
        let grade = G * (path[j].z - path[i].z) / ds[i];
        for s in 0..count {
            let frac = (s as f64 + 0.5) / count as f64;
            let pos = ds[i] * frac + p.look;
            let dt = step / v;
            let aim = if pos < 0.0 {
                let b = (i + n - 1) % n;
                target[i] + (target[i] - target[b]) * (pos / ds[b]).max(-1.)
            } else if pos > ds[i] {
                target[j] + (target[(j + 1) % n] - target[j]) * ((pos - ds[i]) / ds[j]).min(1.)
            } else {
                target[i] + (target[j] - target[i]) * (pos / ds[i])
            };
            let tau = if aim > requested { p.delay } else { p.lag };
            requested += (aim - requested) * dt / (tau + dt);
            let acceleration = p.friction * G * (1.0 - v / requested.max(1.0)) / p.response;
            // Learn the upper envelope of drive from the initial reference. The speed controller
            // has less response near the requested speed, even when more power is available.
            if gear < 5 && v > UP[gear] && cut < 0.001 {
                gear += 1;
                cut = p.shift;
            } else if gear > 2 && v < LIMITS[gear] && cut < 0.001 {
                gear -= 1;
                cut = p.shift * 0.72;
            }
            let rev = v.floor() as usize;
            let table = &engine.0[gear];
            let accel = table[rev] + (table[rev + 1] - table[rev]) * (v - rev as f64);
            let lateral = (v * v * (k[i] + frac * (k[j] - k[i])) / (p.friction * G))
                .abs()
                .min(1.0);
            let full = accel * p.power * (1.0 - p.drag * lateral.powi(2));
            let available = (1.0 - cut.min(dt) / dt) * full - grade;
            cut = (cut - dt).max(0.0);
            let response = if acceleration > driver {
                dt / (dt + 0.09)
            } else {
                1.0
            };
            driver += response * (acceleration - driver);
            // Brake pedal gain is much higher than the positive-throttle gain.
            let ax = if v > requested {
                (-p.brake * G * (1.0 - 0.50 * lateral.powi(2)))
                    .max(10.0 * (requested - v) - 0.25 * grade)
            } else {
                available.min(driver.max(0.0))
            };
            let next = (v * v + 2.0 * step * ax).max(4.0).sqrt().min(MAXIMUM);
            time += 2.0 * step / (v + next);
            v = next;
        }
    }
    Output {
        elapsed: time,
        count: n,
        trace,
    }
}

fn read_all() -> Vec<f64> {
    let mut text = String::new();
    io::stdin().read_to_string(&mut text).unwrap();
    text.split_whitespace()
        .map(|s| s.parse::<f64>().unwrap())
        .collect()
}

fn read_engine(data: &[f64]) -> Engine {
    let mut engine = Engine([[0.; 61]; 6]);
    for g in 0..6 {
        engine.0[g].copy_from_slice(&data[g * 61..(g + 1) * 61]);
    }
    engine
}

fn read_route(data: &[f64]) -> Vec<Knot> {
    data.chunks_exact(4)
        .enumerate()
        .map(|(i, r)| Knot {
            xy: V(r[0], r[1]),
            z: r[2],
            bound: r[3],
            station: i as f64,
        })
        .collect()
}

fn main() {
    let data = read_all();
    let engine = read_engine(&data);
    let mode = data[366] as usize;
    let ns = data[367] as usize;
    let all: Vec<Params> = data[368..368 + 15 * ns]
        .chunks_exact(15)
        .map(Params::from)
        .collect();
    let mut at = 368 + 15 * ns;
    while at < data.len() {
        let size = data[at] as usize;
        assert!(size > 8 && at + 1 + size * 4 <= data.len());
        at += 1;
        let points = read_route(&data[at..at + size * 4]);
        for &setting in &all {
            let result = forecast(&points, &engine, setting, mode != 0);
            print!("{:.8} {}", result.elapsed, result.count);
            if mode == 2 {
                let observed = &data[at + 4 * size..at + 5 * size];
                let mut mae = 0.;
                let mut mean = 0.;
                let mut squared = 0.;
                for (i, t) in result.trace.iter().enumerate() {
                    let error = t.1 - observed[i];
                    mae += error.abs();
                    mean += error;
                    squared += error * error;
                }
                let n = size as f64;
                print!(
                    " {:.6} {:.6} {:.6}",
                    mae / n,
                    mean / n,
                    (squared / n).sqrt()
                );
            } else {
                for (s, v, r, k) in result.trace {
                    print!(" {:.6} {:.6} {:.6} {:.7}", s, v, r, k);
                }
            }
            println!();
        }
        at += (if mode == 2 { 5 } else { 4 }) * size;
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn constant_radius_matches_centripetal_limit() {
        let points: Vec<_> = (0..100)
            .map(|i| {
                let t = std::f64::consts::TAU * (i as f64) / 100.;
                Knot {
                    xy: V(t.cos(), t.sin()) * 83.,
                    z: 0.,
                    bound: 9.,
                    station: i as f64,
                }
            })
            .collect();
        let k: Vec<f64> = (0..100)
            .map(|i| {
                curvature(
                    points[i].xy,
                    points[(i + 1) % 100].xy,
                    points[(i + 2) % 100].xy,
                )
            })
            .collect();
        let p = Params::from(&[
            16., 8., 0.35, 1., 2., 1., 0.9, 1., 0.3, 0.2, 0.1, 0.95, 0.07, 0.2, 1.5,
        ]);
        for v in braking(&k, &[5.2; 100], p) {
            assert!((v - (0.9 * G * 83.).sqrt()).abs() < 1e-6);
        }
        assert_eq!(plan_points(&points, p).len(), points.len());
        let profile = forecast(&points, &Engine([[2.; 61]; 6]), p, true);
        assert!(profile.elapsed.is_finite() && profile.elapsed > 10.);
        assert_eq!(profile.trace.len(), points.len());
    }
}
