"""Fixed Blender background geometry QA. Only bounded vertices/faces JSON is loaded."""
import collections
import json
import math
from pathlib import Path
import sys

import bpy


def main():
    source, report, output = sys.argv[sys.argv.index("--") + 1:]
    source, report = Path(source), Path(report)
    if source.parent != report.parent or report.exists() or source.stat().st_size > 16 * 1024 * 1024:
        raise ValueError("Invalid isolated QA paths")
    data = json.loads(source.read_text(encoding="utf-8"))
    if set(data) != {"vertices", "faces"}:
        raise ValueError("Geometry input only")
    vertices, faces = data["vertices"], data["faces"]
    if not 3 <= len(vertices) <= 100000 or not 1 <= len(faces) <= 100000:
        raise ValueError("Geometry budget exceeded")
    for vertex in vertices:
        if len(vertex) != 3 or any(type(x) not in (int, float) or abs(x) > 1e6 or not math.isfinite(x) for x in vertex):
            raise ValueError("Invalid vertex")
    for face in faces:
        if not 3 <= len(face) <= 64 or len(set(face)) != len(face) or any(type(x) is not int or not 0 <= x < len(vertices) for x in face):
            raise ValueError("Invalid face")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    mesh = bpy.data.meshes.new("CAS_QA_Mesh")
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    mesh.calc_loop_triangles()
    obj = bpy.data.objects.new("CAS_QA_Mesh", mesh)
    bpy.context.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    edge_counts = collections.Counter(tuple(sorted((face[i], face[(i + 1) % len(face)]))) for face in faces for i in range(len(face)))
    used = set(index for face in faces for index in face)
    result = {"blender_version": bpy.app.version_string, "vertices": len(mesh.vertices),
              "faces": len(mesh.polygons), "triangles": len(mesh.loop_triangles),
              "edges": len(mesh.edges), "boundary_edges": sum(count == 1 for count in edge_counts.values()),
              "nonmanifold_edges": sum(count > 2 for count in edge_counts.values()),
              "unused_vertices": len(vertices) - len(used),
              "degenerate_faces": sum(face.area <= 1e-12 for face in mesh.polygons),
              "bounds": {"min": [min(v[i] for v in vertices) for i in range(3)],
                         "max": [max(v[i] for v in vertices) for i in range(3)]},
              "rigging_qualified": False, "game_acceptance_qualified": False}
    if output != "none":
        target = Path(output)
        if target.parent != source.parent or target.exists() or target.suffix != ".glb":
            raise ValueError("Fresh QA GLB only")
        bpy.ops.export_scene.gltf(filepath=str(target), export_format="GLB", use_selection=True,
                                  export_animations=False, export_materials="NONE")
        result["exported_glb"] = True
    with report.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2, allow_nan=False)


if __name__ == "__main__":
    main()
