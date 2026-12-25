// A moving planning window for the offline driver. Compiled with the types and IO of forecast.rs.
const MIN_H: f64 = 30.; // m
const MAX_H: f64 = 300.; // m
const START: f64 = 125.; // m of run-in
const CONTROL_STEP: f64 = 0.1; // m maximum transverse update per tick
const SPEED_FLOOR: f64 = 2.; // m/s safety floor for failed numerical scenarios

impl Default for Knot {
    fn default() -> Self {
        Self {
            xy: V::default(),
            z: 0.,
            station: 0.,
            bound: 0.,
        }
    }
}

#[derive(Clone, Copy, Default)]
struct Vertex {
    knot: Knot,
    s: f64, // m from timing gate along the submitted loop
    normal: V,
    margin: f64, // m of allowed smoothing
    position: V,
    shift: f64, // m of lateral motion from input
    old: f64,
    stress: V,
    length: f64,
    k: f64,
    plan: f64, // squared speed
}

impl Vertex {
    fn new(knot: Knot, s: f64, incoming: V, outgoing: V, radius: f64) -> Self {
        let factor = (2. / (incoming + outgoing).len().max(1.7)).max(1.);
        Self {
            knot,
            s,
            normal: (incoming + outgoing).left().unit(),
            margin: radius * (1. + 5. * (factor - 1.)),
            position: knot.xy,
            ..Self::default()
        }
    }

    fn distance(self, other: Self) -> f64 {
        let d = self.position - other.position;
        (d.dot(d) + (self.knot.z - other.knot.z).powi(2)).sqrt()
    }

    fn midpoint(self, b: Self) -> Self {
        let center = (self.knot.xy + b.knot.xy) * 0.5;
        let position = (self.position + b.position) * 0.5;
        let normal = (b.position - self.position).unit().left();
        let k = Knot {
            xy: center,
            station: self.knot.station + 0.5,
            z: (self.knot.z + b.knot.z) * 0.5,
            bound: (self.knot.bound + b.knot.bound) * 0.5,
        };
        Self {
            knot: k,
            position,
            s: (self.s + b.s) * 0.5,
            margin: (self.margin + b.margin) * 0.5,
            normal,
            shift: normal.dot(position - center),
            k: (self.k + b.k) * 0.5,
            ..Self::default()
        }
    }
}

fn extent(v: f64, a: f64) -> f64 {
    let v2 = v * v;
    (3. * v + std::f64::consts::FRAC_PI_4 * v2 / a)
        .min(v2 / (0.4 * G))
        .clamp(MIN_H, MAX_H)
}

fn split(x: &mut Vec<Vertex>, front: f64, v: f64, scale: f64) -> bool {
    let mut ahead = x[0].s - front;
    for i in 0..x.len() - 1 {
        let d = x[i].distance(x[i + 1]);
        let limit = (v * 0.5).max(6.) + 0.5 * (ahead - v.max(20.)).max(0.);
        let bend = d * 0.5 * x[i].k.abs().max(x[i + 1].k.abs());
        if d > limit * scale || (ahead < 20. && d > 4. && bend > 0.29661) {
            let mid = x[i].midpoint(x[i + 1]);
            x.insert(i + 1, mid);
            return true;
        }
        ahead += d;
    }
    false
}

fn adjust(x: &mut [Vertex], front: f64, dt: f64, p: Params) {
    // Smooth only points already in view. Endpoints of the active window are held.
    let mut incoming = (x[1].position - x[0].position).unit();
    for i in 1..x.len() - 1 {
        let next = (x[i + 1].position - x[i].position).unit();
        let jump = next - incoming;
        x[i].stress = jump * jump.len();
        incoming = next;
    }
    for i in 1..x.len() - 1 {
        let f = x[i].stress * 2. - x[i + 1].stress - x[i - 1].stress;
        let mut d = f.dot(x[i].normal).clamp(-CONTROL_STEP, CONTROL_STEP);
        let b = &mut x[i];
        if b.old * d < 0. {
            d = 0.;
        }
        b.old = d;
        b.shift = (b.shift + d).clamp(-b.margin, b.margin);
        b.position = b.knot.xy + b.normal * b.shift;
    }
    // Approximate the deviation of the front point by the transverse error of an earlier path.
    if p.spread > 0. {
        let f = ((front - x[0].s) / (x[1].s - x[0].s)).clamp(0., 1.);
        let bias = (1. - f) * (p.preview * x[0].knot.bound - x[0].shift)
            + f * (p.preview * x[1].knot.bound - x[1].shift);
        let n = (x[1].position - x[0].position).unit().left();
        let mut last = x.len() - 1;
        for i in 1..x.len() - 1 {
            if n.dot((x[i + 1].position - x[i].position).unit()).abs() > 0.50 {
                last = i;
                break;
            }
        }
        let end = x[last].s;
        let gain = dt * p.spread * bias / (end - x[0].s);
        for b in &mut x[..last] {
            let d = gain * (end - b.s) * b.normal.dot(n);
            b.shift = (b.shift + d).clamp(-2. * b.margin, 2. * b.margin);
            b.position = b.knot.xy + b.normal * b.shift;
        }
    }
    let mut ahead: f64 = 0.;
    let last = x.len() - 1;
    for i in 0..last {
        x[i].length = x[i].distance(x[i + 1]);
        if i == 0 {
            continue;
        }
        let a = x[i - 1].position;
        let b = x[i].position;
        let k = curvature(a, b, x[i + 1].position);
        let q = curvature(a, b, x[(i + 2).min(last)].position);
        let obs = if k.abs() <= q.abs() { k } else { q };
        let rate = dt * (5. + 0.005 * ahead * ahead).min(100.);
        x[i].k += (obs - x[i].k) * rate / (1. + rate);
        ahead += x[i].length;
    }
}

fn envelope(x: &mut [Vertex], front: f64, a: f64) -> (f64, f64) {
    let last = x.len() - 1;
    x[last].plan = (1100. * a).sqrt();
    for i in (0..last).rev() {
        let diff = (x[i + 1].knot.z - x[i].knot.z) / x[i].length;
        let aa = a * (1. - diff * diff).max(0.5).sqrt();
        let cap = aa / x[i].k.abs().max(1e-10);
        let b = x[i + 1].plan;
        let d = 2. * x[i].length;
        x[i].plan = if cap <= b {
            cap
        } else {
            let begin = b + d * available(b, x[i + 1].k, a);
            let back = b + d * available(begin, x[i].k, aa);
            let refined = if back < begin {
                b + d * available(back, x[i].k, aa)
            } else {
                begin
            };
            cap.min(begin.min(refined))
        };
    }
    let f = ((front - x[0].s) / (x[1].s - x[0].s)).clamp(0., 1.);
    let r = (1. - f) * x[0].plan.sqrt() + f * x[1].plan.sqrt();
    (r, (1. - f) * x[0].k + f * x[1].k)
}

fn forecast(points: &[Knot], engine: &Engine, p: Params, record: bool) -> Output {
    let n = points.len();
    let mut map = Vec::with_capacity(n);
    let mut length = 0.;
    for i in 0..n {
        let u = (points[i].xy - points[(i + n - 1) % n].xy).unit();
        let f = (points[(i + 1) % n].xy - points[i].xy).unit();
        map.push(Vertex::new(points[i], length, u, f, p.radius));
        length += points[i].dist(points[(i + 1) % n]);
    }
    let mut s = -START.min(length * 0.4);
    let mut at = map.partition_point(|b| b.s <= s + length).saturating_sub(1);
    let mut next = at;
    let mut clock = 0.;
    let mut first = 0.;
    let mut window = Vec::<Vertex>::with_capacity(80);
    let mut trace = Vec::with_capacity(if record { n } else { 0 });
    let mut extras = 0;
    let a = p.friction * G;
    let dt = 1. / (p.pre as f64).max(12.);
    let mut v = MAXIMUM;
    let mut gear = 5;
    let mut cut: f64 = 0.;
    let mut requested = MAXIMUM;
    let mut driver = 0.;
    let mut pending = 0;
    while s < length {
        let front = s + p.look;
        let end = front + extent(v, a);
        while window.len() < 4 || window.last().unwrap().s < end {
            let mut node = map[next % n];
            node.s += length * ((next / n) as f64 - 1.);
            window.push(node);
            next += 1;
        }
        if split(&mut window, front, v, p.split) && front >= 0. && front < length {
            extras += 1;
        }
        adjust(&mut window, front, dt, p);
        while window.len() >= 3 && window[1].s <= front {
            window.remove(0);
        }
        window[0].stress = V::default();
        let (raw, curve) = envelope(&mut window, front, a);
        let tau = if raw > requested { p.delay } else { p.lag };
        requested += (raw - requested) * dt / (tau + dt);
        if gear < 5 && v > UP[gear] && cut < 0.001 {
            gear += 1;
            cut = p.shift;
        } else if gear > 2 && v < LIMITS[gear] && cut < 0.001 {
            gear -= 1;
            cut = 0.72 * p.shift;
        }
        while map[(at + 1) % n].s + length * (((at + 1) / n) as f64 - 1.) <= s {
            at += 1;
        }
        let i = at % n;
        let j = (i + 1) % n;
        let d = points[i].dist(points[j]);
        let grade = G * (points[j].z - points[i].z) / d;
        let rev = v.floor() as usize;
        let t = &engine.0[gear];
        let base = t[rev] + (t[rev + 1] - t[rev]) * (v - rev as f64);
        let lat = (v * v * curve / a).abs().min(1.);
        let full = base * p.power * (1. - p.drag * lat * lat);
        let available = (1. - cut.min(dt) / dt) * full - grade;
        cut = (cut - dt).max(0.);
        let request = a * (1. - v / requested.max(1.)) / p.response;
        driver += (request - driver)
            * if request > driver {
                dt / (dt + 0.09)
            } else {
                1.
            };
        let ax = if v > requested {
            (-p.brake * G * (1. - 0.50 * lat * lat)).max(10. * (requested - v) - 0.25 * grade)
        } else {
            available.min(driver.max(0.))
        };
        let next_v = (v + dt * ax).clamp(SPEED_FLOOR, MAXIMUM);
        let progress = 0.5 * (v + next_v) * dt;
        let next_s = s + progress;
        if s < 0. && next_s >= 0. {
            first = clock - s / progress * dt;
        }
        while pending < n && map[pending].s <= next_s {
            let f = (map[pending].s - s) / progress;
            if record {
                trace.push((
                    clock + f * dt - first,
                    v + f * (next_v - v),
                    requested,
                    curve,
                ));
            }
            pending += 1;
        }
        v = next_v;
        clock += dt;
        s = next_s;
        if s >= length {
            clock -= (s - length) / progress * dt;
        }
    }
    Output {
        elapsed: clock - first,
        count: n + extras,
        trace,
    }
}

#[cfg(test)]
mod horizon_tests {
    use super::*;

    fn test_params() -> Params {
        Params::from(&[
            30., 0., 0.37, 1., 2., 0., 0.9, 0.98, 0.31, 0.25, 0.04, 0.92, 0.12, 0.14, 1.,
        ])
    }

    #[test]
    fn finite_periodic_clock_and_signed_turn() {
        let n = 128;
        let r = 86.;
        let test: Vec<Knot> = (0..n)
            .map(|i| {
                let a = std::f64::consts::TAU * i as f64 / n as f64;
                Knot {
                    xy: V(a.cos() * r, a.sin() * r),
                    station: i as f64,
                    ..Knot::default()
                }
            })
            .collect();
        let res = forecast(&test, &Engine([[2.; 61]; 6]), test_params(), true);
        assert_eq!(res.trace.len(), n);
        assert_eq!(res.count, n);
        assert!(res.trace[0].0.abs() < 1e-10);
        assert!(res.elapsed > 10. && res.elapsed < 25.);
        assert!(res.trace.windows(2).all(|ab| ab[0].0 < ab[1].0));
        assert!((res.trace[n / 2].3 - 1. / r).abs() < 0.001);
        assert!((res.trace[n / 2].1 - (r * 0.9 * G).sqrt()).abs() < 0.5);
    }

    #[test]
    fn splitting_adds_only_one_new_vertex_per_frame() {
        let mut plan: Vec<Vertex> = (0..6)
            .map(|i| {
                let s = i as f64 * 12.;
                let k = Knot {
                    xy: V(s, 0.),
                    z: 2. * s,
                    ..Knot::default()
                };
                Vertex::new(k, s, V(1., 0.), V(1., 0.), 0.37)
            })
            .collect();
        assert!(split(&mut plan, 0., 20., 1.));
        assert_eq!(plan.len(), 7);
        assert_eq!(plan[1].s, 6.);
        assert_eq!(plan[1].knot.z, 12.);
    }
}
