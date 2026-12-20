"""Optimize the same primary sectors with a learned correction to the offline clock."""
import argparse
from dataclasses import dataclass
from pathlib import Path

from . import bench, brake_fit, explore, residual, stride

VERSION = "interlagos-primary-local-1"


@dataclass(frozen=True)
class Search(stride.Search):
    trust: float = .85  # fraction of fitted residual change in the objective
    training: int = brake_fit.LAST  # latest calibration wave
    risk: float = .0  # s per unit decrease of nearest training covariance


DESIGNS = {
    "local-base": Search(70391, iterations=64, batch=36),
    "local-rapid": Search(71023,"mesh-flow",support=.108,trust=.95,hinge=.14,force=1.15),
    "local-safe": Search(73121,"grip-entry-wide",support=.192,trust=.75,hinge=.25,risk=.12),
    "local-inset": Search(74077,"grip-inset",support=.14,trust=1.,force=1.55,fast=False),
}


class Correction:
    version = VERSION

    def __init__(self, specification):
        self.spec = specification

    def configure(self,root,course):
        self.course = course
        motor, scenarios, self.model = residual.load(root,self.spec.training)
        file = root/explore.NAME/"offline"/f"residual-fit-{self.spec.training:03d}.json"
        self.digest = bench.digest(file.read_bytes())
        return motor, scenarios

    def estimate(self,route,results):
        return self.model.predict(residual.fields(self.course,route,results))

    def start(self,route,results,groups):
        self.prior = dict(calibration_sha256=self.digest,**self.estimate(route,results))
        self.index = {g.span:i for i,g in enumerate(groups)}

    def prepare(self,cases,results):
        self.batch = [self.estimate(c["route"],y) for c,y in zip(cases,zip(*results,strict=True),strict=True)]

    def change(self,features,k):
        def difference(key):
            return features[key][k]-self.prior[key][k]
        return self.spec.trust*(difference("local")-difference("blend"))-self.spec.risk*difference("nearness")

    def sector(self,j,span):
        # The base clock includes the wider approach and exit. Apply the learned
        # discrepancy over only this partition to avoid charging adjacent edits.
        return self.change(self.batch[j],self.index[span])

    def total(self,route,results,trial):
        trial["estimate"] = view = self.estimate(route,results)
        return sum(self.change(view,k) for k in range(len(self.index)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest",type=Path,default=explore.DEFAULT)
    parser.add_argument("--tag",default=explore.SERIES)
    parser.add_argument("names",nargs="+",choices=DESIGNS)
    args = parser.parse_args()
    for name in args.names:
        stride.screen(name,args.manifest,args.tag,Correction(DESIGNS[name]))
