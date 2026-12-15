from pathlib import Path
import sys
from dataclasses import replace
from bioslide.reader import SyntheticReader
from bioslide.roi import fixed_roi
from bioslide.roi_export import export_batch
from bioslide.fluorescence import ChannelStyle
from bioslide.image_layout_bridge import list_bundles,build_project
root=Path(sys.argv[1]);root.mkdir()
with SyntheticReader(width=300,height=300) as r:
    rows=[replace(fixed_roi(80,80,80,80,0,"pixels",r.info),group="Control"),
          replace(fixed_roi(210,210,100,80,0,"pixels",r.info),group="Model")]
    styles=(ChannelStyle(True,(0,0,255),0,1000),ChannelStyle(True,(0,255,0),0,2000))
    export_batch(r,rows,root/"batch",source="synthetic.tif",native=False,styles=styles,aliases=["DAPI","IBA1"])
build_project(list_bundles(root/"batch"),root/"figure",mode="if",labels=["Control","Model"])
