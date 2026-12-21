#!/bin/python3
# -*- coding: utf-8 -*-
import sys
import yaml


def main():
    if len(sys.argv) < 3:
        print("Usage: yml2reg.py <yaml_file> <protocol>")
        sys.exit(1)

    protocol = sys.argv[2]
    with open(sys.argv[1], "r", encoding="utf-8") as file:
        data = yaml.safe_load(file)

    yml2regfile(data, protocol)


def yml2regfile(data, protocol):
    """Reuse the maintained register generator; keep the CRG-specific interface."""
    import copy
    import runpy
    from pathlib import Path
    if protocol != "apb":
        raise ValueError("CRG register generation currently implements APB only; no placeholder bus RTL")
    data = copy.deepcopy(data)
    for register in data["registers"]:
        for field in register["fields"]:
            field["name"] = register["name"] + "_" + field["name"]
    scripts = Path(__file__).resolve().parents[3] / "yml2reg" / "scripts"
    backend = scripts / "yml2reg.py"
    if not backend.is_file():
        raise FileNotFoundError("CRG requires the sibling yml2reg skill; install both from the same kit export")
    loaded = sys.modules.get("yml_model")
    if loaded is not None and Path(loaded.__file__).resolve() != (scripts / "yml_model.py").resolve():
        raise RuntimeError("A different yml_model is already loaded; refusing mixed generator versions")
    previous = list(sys.path)
    try:
        sys.path.insert(0, str(scripts))
        return runpy.run_path(str(backend))["yml2regfile"](data, protocol)
    finally:
        sys.path[:] = previous


if __name__ == "__main__":
    main()
