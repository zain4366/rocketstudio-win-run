"""Reads the VTK file of a flow field with VTK itself, the library of ParaView, and writes down what it holds (verify_T28 X1; tools/run_T28.py vtk).

Runs under any Python that has the "vtk" package, or under ParaView's pvpython; nothing of the app is imported here.
Usage: python vtk_read.py flow_field.vtk out.json"""

import json
import sys

import numpy as np

try:
    from vtkmodules.util.numpy_support import vtk_to_numpy
    from vtkmodules.vtkCommonCore import vtkVersion
    from vtkmodules.vtkCommonDataModel import VTK_QUAD
    from vtkmodules.vtkFiltersVerdict import vtkCellSizeFilter
    from vtkmodules.vtkIOLegacy import vtkUnstructuredGridReader
except ImportError as exc:
    sys.exit(f"this Python has no VTK: {exc}")


def main(source, target):
    r = vtkUnstructuredGridReader()
    r.SetFileName(source)
    r.ReadAllScalarsOn()
    r.ReadAllVectorsOn()
    r.Update()
    g = r.GetOutput()
    if r.GetErrorCode() or not g.GetNumberOfCells():
        sys.exit(f"VTK could not read the file (error {r.GetErrorCode()})")
    size = vtkCellSizeFilter()
    size.SetInputConnection(r.GetOutputPort())
    size.ComputeAreaOn()
    size.Update()
    area = vtk_to_numpy(size.GetOutput().GetCellData().GetArray("Area")).astype(float)
    n = g.GetNumberOfCells()
    kinds = {g.GetCellType(i) for i in range(n)}
    weight = np.arange(1, n + 1) / n
    fields, data = {}, g.GetCellData()
    for k in range(data.GetNumberOfArrays()):
        a = vtk_to_numpy(data.GetArray(k)).astype(float)
        a = np.sqrt((a * a).sum(axis=1)) if a.ndim == 2 else a
        fields[data.GetArrayName(k)] = {"min": float(a.min()), "max": float(a.max()), "mean": float(a.mean()), "weighted": float((a * weight).sum() / n)}
    out = {"read_with": f"VTK {vtkVersion.GetVTKVersion()}", "header": r.GetHeader(), "file": {"cells": n, "points": g.GetNumberOfPoints(), "cell_types": ["quad" if k == VTK_QUAD else str(k) for k in sorted(kinds)], "area_m2": float(area.sum()), "fields": fields}}
    with open(target, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1)
    print(out["read_with"], n, "cells", len(fields), "fields")


if __name__ == "__main__":
    main(*sys.argv[1:3])
