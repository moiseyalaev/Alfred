# Furniture of the home map

`furniture.py` models every piece in Blender, with code, and stores in its corners how much its own shape shades it. `pack.mjs` makes the file small. The result is `../src/assets/furniture.glb`, which is checked in, so building the app doesn't need Blender.

To change or add a piece:

```bash
python3 -m venv /tmp/blender && /tmp/blender/bin/pip install bpy   # Blender as a Python module, made with 5.3.1
/tmp/blender/bin/python furniture.py /tmp/furniture.glb            # a few seconds; --blend before the path also saves a .blend to look at
npm i --no-save @gltf-transform/core @gltf-transform/extensions @gltf-transform/functions
node pack.mjs /tmp/furniture.glb ../src/assets/furniture.glb
```

A new kind also needs a line in `../src/hooks/furniture.js`, in `Furniture` in `backend/house_map.py` and in `docs/home-map.md`.
