"""Blender の中で動くスクリプト。scene.json を読んで置き、カメラごとに書き出す。

    blender -b --factory-startup --python-exit-code 1 --python build_scene.py -- scene.json 出力先

- 使うのは bpy と標準ライブラリだけ（massing_render は Blender の Python に入っていない）
- 形・カメラ・太陽・灯りは Python 側で計算済み。ここでは置くだけで、計算を足さない（docs/adr/0003）
- Blender の版でマテリアルの入力名や設定の書き方が変わるので、候補を順に試す（_input・_set_first）
- 書き出したものは render_result.json に書く（Python 側はこれを読む）
"""

from __future__ import annotations

import array
import json
import math
import sys
import time
from pathlib import Path

import bpy

#: オブジェクトの名前の長さの上限（Blender は 63 バイトで切る）
NAME_MAX = 63
#: カメラ・光のオブジェクトの名前の前置き。部品の名前は英数字と _ - だけなので、":" で重ならない
CAMERA_PREFIX = "cam:"
LIGHT_PREFIX = "light:"
#: 凹凸の高さ [m]（高さの地図の 0〜1 がこの幅になる）
BUMP_DISTANCE = 0.004
#: 輝度の重み（Rec.709）
LUMA = (0.2126, 0.7152, 0.0722)


def log(msg: str) -> None:
    """ログ（blender.log に残る）。"""
    print(f"[massing-render] {msg}", flush=True)


def _input(node, *names):
    """入力を名前の候補から探す（Blender の版で名前が変わる）。"""
    for n in names:
        if n in node.inputs:
            return node.inputs[n]
    raise KeyError(f"{node.bl_idname} に入力 {names} がありません")


def _output(node, *names):
    for n in names:
        if n in node.outputs:
            return node.outputs[n]
    raise KeyError(f"{node.bl_idname} に出力 {names} がありません")


def _set_first(obj, attr: str, *values) -> str | None:
    """値の候補を順に試し、入った値を返す。"""
    for v in values:
        try:
            setattr(obj, attr, v)
            return v
        except (TypeError, ValueError):
            continue
    return None


def _use_nodes(idblock) -> None:
    # Blender 5 では常にノードを使い、use_nodes は読むだけで非推奨の警告が出る
    if bpy.app.version < (5, 0, 0) and not idblock.use_nodes:
        idblock.use_nodes = True


# --- 書き出しの設定 -------------------------------------------------------------------


def setup_render(scene, spec: dict) -> str:
    """Cycles にし、GPU があれば使う。使った装置の名前を返す。"""
    scene.render.engine = "CYCLES"
    cycles = scene.cycles
    cycles.samples = int(spec["samples"])
    cycles.use_denoising = True
    cycles.max_bounces = 6
    device = "CPU"
    try:
        prefs = bpy.context.preferences.addons["cycles"].preferences
        for kind in ("OPTIX", "CUDA", "HIP", "METAL", "ONEAPI"):
            try:
                prefs.compute_device_type = kind
            except (TypeError, ValueError):
                continue
            prefs.get_devices()
            devs = [d for d in prefs.devices if d.type == kind]
            if devs:
                for d in prefs.devices:
                    d.use = d.type == kind
                device = kind
                break
    except (KeyError, AttributeError) as e:
        log(f"GPU を調べられません（CPU で書き出します）: {e}")
    cycles.device = "GPU" if device != "CPU" else "CPU"
    view = _set_first(scene.view_settings, "view_transform", "AgX", "Filmic", "Standard")
    scene.view_settings.exposure = 0.0
    scene.render.film_transparent = False
    settings = scene.render.image_settings
    _set_first(settings, "media_type", "IMAGE")
    settings.file_format = "PNG"
    settings.color_mode = "RGB"
    settings.color_depth = "8"
    scene.render.resolution_percentage = 100
    log(f"Cycles・{device}・{spec['samples']} サンプル・表示変換 {view}")
    return device


# --- 材料 ---------------------------------------------------------------------------

_images: dict[str, object] = {}
_means: dict[str, float] = {}


def _image(path: str, non_color: bool):
    key = f"{path}|{non_color}"
    if key not in _images:
        img = bpy.data.images.load(path, check_existing=False)
        if non_color:
            _set_first(img.colorspace_settings, "name", "Non-Color", "Raw", "Linear")
        _images[key] = img
    return _images[key]


def _srgb_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _mean_luminance(img) -> float:
    """色の地図の平均の輝度（線形）。素材の明暗を「平均で割った比」で使うため。"""
    key = img.filepath
    if key not in _means:
        w, h = img.size
        buf = array.array("f", [0.0]) * (w * h * img.channels)
        img.pixels.foreach_get(buf)
        step = img.channels * 7
        total = 0.0
        n = 0
        for i in range(0, len(buf) - 3, step):
            total += sum(k * _srgb_to_linear(buf[i + j]) for j, k in enumerate(LUMA))
            n += 1
        _means[key] = max(total / max(n, 1), 1e-4)
    return _means[key]


def _fade_weight(nt, fade: dict):
    """カメラからの距離で 1 → 0 になる重み。遠くの地面の質感と凹凸を消す（水面の波のように見えるため）。"""
    cam = nt.nodes.new("ShaderNodeCameraData")
    mr = nt.nodes.new("ShaderNodeMapRange")
    mr.interpolation_type = "SMOOTHSTEP"
    mr.clamp = True
    _input(mr, "From Min").default_value = fade["fade_start"]
    _input(mr, "From Max").default_value = fade["fade_end"]
    _input(mr, "To Min").default_value = 1.0
    _input(mr, "To Max").default_value = 0.0
    nt.links.new(_output(cam, "View Distance"), _input(mr, "Value"))
    return _output(mr, "Result")


def _math(nt, op: str, a, b):
    """数のノード。a・b は出力のソケットか数。"""
    n = nt.nodes.new("ShaderNodeMath")
    n.operation = op
    for i, v in enumerate((a, b)):
        if isinstance(v, int | float):
            n.inputs[i].default_value = float(v)
        else:
            nt.links.new(v, n.inputs[i])
    return n.outputs[0]


def _box_vector(nt, size_m: float):
    """物の座標（= 世界の座標、メートル）を、素材の1枚の大きさで割る。UV を持たないので箱で貼る。"""
    tc = nt.nodes.new("ShaderNodeTexCoord")
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.vector_type = "POINT"
    s = 1.0 / size_m
    _input(mp, "Scale").default_value = (s, s, s)
    nt.links.new(_output(tc, "Object"), _input(mp, "Vector"))
    return _output(mp, "Vector")


def _tex(nt, img, vector):
    t = nt.nodes.new("ShaderNodeTexImage")
    t.image = img
    t.projection = "BOX"
    t.projection_blend = 0.25
    t.interpolation = "Linear"
    nt.links.new(vector, _input(t, "Vector"))
    return t


def _textured(nt, bsdf, spec: dict, files: dict, fade: dict) -> None:
    """材料の色を保ち、素材の明暗だけを使う。凹凸は高さの地図から作る。どちらも遠くで消す。"""
    vec = _box_vector(nt, float(files["size_m"]))
    weight = _fade_weight(nt, fade)
    color_img = _image(files["color"], non_color=False)
    mean = _mean_luminance(color_img)
    tex = _tex(nt, color_img, vec)
    bw = nt.nodes.new("ShaderNodeRGBToBW")
    nt.links.new(_output(tex, "Color"), _input(bw, "Color"))
    # 係数 = 1 + 強さ·重み·(輝度/平均 − 1)
    ratio = _math(nt, "MULTIPLY_ADD", bw.outputs[0], 1.0 / mean)
    ratio.node.inputs[2].default_value = -1.0
    sw = _math(nt, "MULTIPLY", weight, float(spec["texture_strength"]))
    factor = _math(nt, "ADD", _math(nt, "MULTIPLY", ratio, sw), 1.0)
    scale = nt.nodes.new("ShaderNodeVectorMath")
    scale.operation = "SCALE"
    _input(scale, "Vector").default_value = spec["color"]
    nt.links.new(factor, _input(scale, "Scale"))
    nt.links.new(_output(scale, "Vector"), _input(bsdf, "Base Color"))

    if float(spec.get("bump", 0)) > 0:
        if files.get("height"):
            h = _tex(nt, _image(files["height"], non_color=True), vec)
            height = _output(h, "Color")
        else:
            height = bw.outputs[0]
        bump = nt.nodes.new("ShaderNodeBump")
        _input(bump, "Distance").default_value = BUMP_DISTANCE
        nt.links.new(_math(nt, "MULTIPLY", weight, float(spec["bump"])), _input(bump, "Strength"))
        nt.links.new(height, _input(bump, "Height"))
        nt.links.new(_output(bump, "Normal"), _input(bsdf, "Normal"))


def make_material(name: str, spec: dict, fade: dict):
    """Principled BSDF の材料を作る。ガラスは不透明にし、映り込み（コート）で見せる。"""
    mat = bpy.data.materials.new(name)
    _use_nodes(mat)
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    nt.links.new(_output(bsdf, "BSDF"), _input(out, "Surface"))
    color = [*spec["color"], 1.0]
    _input(bsdf, "Base Color").default_value = color
    _input(bsdf, "Roughness").default_value = spec["roughness"]
    _input(bsdf, "Metallic").default_value = spec["metallic"]
    if spec["kind"] == "glass":
        # 透ける板にすると、中の何もない空間が黒く写る。不透明にし、空の映り込みで見せる
        _input(bsdf, "Coat Weight", "Coat").default_value = 1.0
        _input(bsdf, "Coat Roughness").default_value = 0.02
        _input(bsdf, "Specular IOR Level", "Specular").default_value = 0.6
    files = spec.get("texture_files")
    if files:
        _textured(nt, bsdf, spec, files, fade)
    mat.diffuse_color = color
    return mat


def emissive_copy(base, obj_name: str, emission: dict | None, gradient: dict | None):
    """夜の光る部品の材料（部品ごとに複製）。gradient は高さで強さを変える（ガラスは上ほど明るく）。"""
    mat = base.copy()
    mat.name = f"{base.name}@{obj_name}"[:NAME_MAX]
    nt = mat.node_tree
    bsdf = next(n for n in nt.nodes if n.bl_idname == "ShaderNodeBsdfPrincipled")
    spec = emission or gradient
    if spec is None:
        raise ValueError(f"{obj_name}: 光の強さ（emission か gradient）がありません")
    _input(bsdf, "Emission Color", "Emission").default_value = [*spec["color"], 1.0]
    strength = _input(bsdf, "Emission Strength")
    if emission:
        strength.default_value = emission["strength"]
    elif gradient:
        tc = nt.nodes.new("ShaderNodeTexCoord")
        sep = nt.nodes.new("ShaderNodeSeparateXYZ")
        nt.links.new(_output(tc, "Object"), sep.inputs[0])
        mr = nt.nodes.new("ShaderNodeMapRange")
        mr.clamp = True
        _input(mr, "From Min").default_value = gradient["z0"]
        _input(mr, "From Max").default_value = gradient["z1"]
        _input(mr, "To Min").default_value = gradient["bottom"]
        _input(mr, "To Max").default_value = gradient["top"]
        nt.links.new(_output(sep, "Z"), _input(mr, "Value"))
        nt.links.new(_output(mr, "Result"), strength)
    return mat


# --- 形・光・空・カメラ -----------------------------------------------------------------


def _link(obj) -> None:
    bpy.context.scene.collection.objects.link(obj)
    if obj.name != obj["mr_name"]:
        raise RuntimeError(
            f"オブジェクトの名前が {obj['mr_name']!r} になりませんでした（{obj.name!r}）。"
            "名前つきパースは名前の完全一致で引くので、ここで止めます"
        )


def make_object(o: dict, mat):
    me = bpy.data.meshes.new(o["name"])
    me.from_pydata([tuple(v) for v in o["vertices"]], [], [tuple(f) for f in o["faces"]])
    me.validate()
    me.update()
    me.materials.append(mat)
    ob = bpy.data.objects.new(o["name"], me)
    ob["mr_name"] = o["name"]
    ob["part"] = o["part"]
    ob["category"] = o["category"]
    ob["role"] = o["role"]
    _link(ob)
    if o.get("bevel", 0) > 0:
        mod = ob.modifiers.new("bevel", "BEVEL")
        mod.width = o["bevel"]
        mod.segments = 2
        mod.limit_method = "ANGLE"
    return ob


def make_light(spec: dict):
    kind = spec["type"]
    lt = bpy.data.lights.new(spec["name"], kind)
    lt.color = spec["color"]
    if kind == "SUN":
        lt.energy = spec["strength"]
        lt.angle = math.radians(spec["angle_deg"])
    else:
        lt.energy = spec["power_w"]
    if kind == "SPOT":
        lt.spot_size = math.radians(spec["spot_size_deg"])
        lt.spot_blend = 0.4
        lt.shadow_soft_size = 0.05
    elif kind == "AREA":
        lt.shape = "RECTANGLE"
        lt.size, lt.size_y = spec["size"]
    elif kind == "POINT":
        lt.shadow_soft_size = 0.15
    name = LIGHT_PREFIX + spec["name"]
    ob = bpy.data.objects.new(name, lt)
    ob["mr_name"] = name
    ob["category"] = "light"
    if "location" in spec:
        ob.location = spec["location"]
    if "rotation_euler" in spec:
        ob.rotation_euler = spec["rotation_euler"]
    _link(ob)
    return ob


def _gradient(nt, zenith, horizon):
    """高さ（向きの z）で地平線の色から天頂の色に変わる空。"""
    tc = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(_output(tc, "Generated"), sep.inputs[0])
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = [*horizon, 1.0]
    ramp.color_ramp.elements[1].color = [*zenith, 1.0]
    ramp.color_ramp.elements[1].position = 0.6
    nt.links.new(_output(sep, "Z"), _input(ramp, "Fac"))
    return _output(ramp, "Color")


def _background(nt, color, strength: float):
    bg = nt.nodes.new("ShaderNodeBackground")
    if isinstance(color, list | tuple):
        _input(bg, "Color").default_value = [*color, 1.0]
    else:
        nt.links.new(color, _input(bg, "Color"))
    _input(bg, "Strength").default_value = strength
    return _output(bg, "Background")


def make_world(scene, spec: dict) -> None:
    """空。昼は、写る空と映り込みだけを空の画像（なければグラデーション）にし、照らすのは太陽と一様な弱い光。"""
    world = bpy.data.worlds.new("world")
    scene.world = world
    _use_nodes(world)
    nt = world.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    if spec["mode"] == "night":
        sky = _background(nt, _gradient(nt, spec["zenith"], spec["horizon"]), spec["strength"])
        nt.links.new(sky, _input(out, "Surface"))
        return
    if spec.get("hdri_file"):
        tc = nt.nodes.new("ShaderNodeTexCoord")
        mp = nt.nodes.new("ShaderNodeMapping")
        mp.vector_type = "POINT"
        _input(mp, "Rotation").default_value = (0.0, 0.0, spec.get("hdri_rotation_z", 0.0))
        nt.links.new(_output(tc, "Generated"), _input(mp, "Vector"))
        env = nt.nodes.new("ShaderNodeTexEnvironment")
        env.image = bpy.data.images.load(spec["hdri_file"], check_existing=True)
        nt.links.new(_output(mp, "Vector"), _input(env, "Vector"))
        # 空の画像の太陽の円盤を消す（太陽はライトで当てる）
        clamp = nt.nodes.new("ShaderNodeVectorMath")
        clamp.operation = "MINIMUM"
        c = spec["hdri_clamp"]
        clamp.inputs[1].default_value = (c, c, c)
        nt.links.new(_output(env, "Color"), clamp.inputs[0])
        sky = _background(nt, clamp.outputs[0], spec["hdri_strength"])
        log(
            f"空の画像: {spec['hdri_file']}（z 軸まわりに {math.degrees(spec['hdri_rotation_z']):.1f}°）"
        )
    else:
        sky = _background(nt, _gradient(nt, spec["zenith"], spec["horizon"]), spec["strength"])
    amb = spec["ambient"]
    ambient = _background(nt, amb["color"], amb["strength"])
    lp = nt.nodes.new("ShaderNodeLightPath")
    seen = _math(nt, "MAXIMUM", _output(lp, "Is Camera Ray"), _output(lp, "Is Glossy Ray"))
    mix = nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(seen, mix.inputs[0])
    nt.links.new(ambient, mix.inputs[1])
    nt.links.new(sky, mix.inputs[2])
    nt.links.new(mix.outputs[0], _input(out, "Surface"))


def make_camera(spec: dict):
    cam = bpy.data.cameras.new(spec["name"])
    cam.type = spec["type"]
    cam.lens = spec["lens_mm"] or 35.0
    cam.sensor_width = spec["sensor_width_mm"]
    cam.sensor_fit = spec["sensor_fit"]
    cam.shift_x = spec["shift_x"]
    cam.shift_y = spec["shift_y"]
    if spec.get("ortho_scale"):
        cam.ortho_scale = spec["ortho_scale"]
    cam.clip_start = spec["clip_start"]
    cam.clip_end = spec["clip_end"]
    name = CAMERA_PREFIX + spec["name"]
    ob = bpy.data.objects.new(name, cam)
    ob["mr_name"] = name
    ob["category"] = "camera"
    ob.location = spec["location"]
    ob.rotation_euler = spec["rotation_euler"]
    _link(ob)
    return ob


# --- 全体 ---------------------------------------------------------------------------


def build(data: dict):
    """scene.json の中身を置く。(scene, カメラの並び, 部品のオブジェクトの並び) を返す。"""
    bpy.ops.wm.read_homefile(use_empty=True)
    scene = bpy.context.scene
    scene.name = data["name"]
    device = setup_render(scene, data["render"])
    fade = data["ground"]
    mats = {name: make_material(name, spec, fade) for name, spec in data["materials"].items()}
    objects = []
    for o in data["objects"]:
        mat = mats[o["material"]]
        if o.get("emission") or o.get("emission_gradient"):
            mat = emissive_copy(mat, o["name"], o.get("emission"), o.get("emission_gradient"))
        objects.append(make_object(o, mat))
    lights = [make_light(lt) for lt in data["lights"]]
    make_world(scene, data["world"])
    cameras = [(c, make_camera(c)) for c in data["cameras"]]
    log(f"置きました: 部品 {len(objects)}・光 {len(data['lights'])}・カメラ {len(cameras)}")
    return scene, cameras, objects, lights, device


def render_all(scene, cameras, objects, out: Path, suffix: str = "") -> list[dict]:
    """カメラごとに書き出す。suffix はファイル名の接尾辞（色分けは _ids）。"""
    images = []
    for spec, cam in cameras:
        hidden = set(spec.get("hidden_categories", []))
        for ob in objects:
            ob.hide_render = ob["category"] in hidden
        scene.camera = cam
        scene.render.resolution_x, scene.render.resolution_y = spec["resolution"]
        file = f"{spec['name']}{suffix}.png"
        scene.render.filepath = str(out / file)
        start = time.perf_counter()
        bpy.ops.render.render(write_still=True)
        log(f"書き出しました: {file}（{time.perf_counter() - start:.1f} 秒）")
        images.append({"camera": spec["name"], "file": file})
    for ob in objects:
        ob.hide_render = False
    if cameras:
        scene.camera = cameras[0][1]
    return images


def _id_material(i: int, color):
    mat = bpy.data.materials.new(f"mr_id_{i:03d}")
    _use_nodes(mat)
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    em = nt.nodes.new("ShaderNodeEmission")
    _input(em, "Color").default_value = [*color, 1.0]
    _input(em, "Strength").default_value = 1.0
    nt.links.new(_output(em, "Emission"), _input(out, "Surface"))
    return mat


def setup_ids(scene, data: dict, objects, lights) -> None:
    """部品ごとの色分けの書き出しに切り替える（元データを保存した後に呼ぶ）。

    色は線形のまま、表示変換なし（Raw）・縁のにじみなし（画素の真ん中の 1 サンプル、幅の小さい箱のフィルタ）・
    ディザなしで書き出す。どれかが欠けると色が戻らず名前が出ない（spec の落とし穴）。
    """
    p = data["ids"]["pass"]
    mats: dict[int, object] = {}
    for ob, o in zip(objects, data["objects"], strict=True):
        i = o["id"]
        if i not in mats:
            mats[i] = _id_material(i, o["id_color"])
        ob.data.materials.clear()
        ob.data.materials.append(mats[i])
    for lt in lights:
        lt.hide_render = True
    world = bpy.data.worlds.new("ids")
    _use_nodes(world)
    nt = world.node_tree
    nt.nodes.clear()
    bg = nt.nodes.new("ShaderNodeBackground")
    _input(bg, "Color").default_value = (0.0, 0.0, 0.0, 1.0)
    nt.links.new(
        _output(bg, "Background"), _input(nt.nodes.new("ShaderNodeOutputWorld"), "Surface")
    )
    scene.world = world

    view = scene.view_settings
    if _set_first(view, "view_transform", p["view_transform"]) is None:
        raise RuntimeError(f"表示変換 {p['view_transform']} がありません。色分けの色が戻りません")
    _set_first(view, "look", "None")
    view.exposure = 0.0
    view.gamma = 1.0
    scene.render.dither_intensity = p["dither"]
    c = scene.cycles
    c.samples = int(p["samples"])
    c.use_denoising = False
    c.use_adaptive_sampling = False
    c.max_bounces = 0
    _set_first(c, "pixel_filter_type", "BOX")
    c.filter_width = p["filter_width"]
    log(f"色分け: 表示変換 {view.view_transform}・フィルタ {c.filter_width}・ディザ {p['dither']}")


def main(argv: list[str]) -> None:
    rest = argv[argv.index("--") + 1 :] if "--" in argv else []
    if len(rest) != 2:
        raise SystemExit("使い方: blender -b --python build_scene.py -- scene.json 出力先")
    scene_path, out = Path(rest[0]), Path(rest[1])
    start = time.perf_counter()
    data = json.loads(scene_path.read_text(encoding="utf-8"))
    if data.get("schema") != "massing-render/scene" or data.get("version") != 1:
        raise SystemExit(
            f"scene.json の形式が違います: {data.get('schema')} 版 {data.get('version')}"
        )
    log(f"Blender {bpy.app.version_string}・{scene_path}")
    scene, cameras, objects, lights, device = build(data)
    out.mkdir(parents=True, exist_ok=True)
    images = render_all(scene, cameras, objects, out)
    blend = out / "scene.blend"
    # 上書きのときに scene.blend1 の控えを作らない（片付けの対象外のファイルを増やさない）
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=str(blend), compress=True)
    ids = []
    if data.get("ids"):
        setup_ids(scene, data, objects, lights)
        ids = render_all(scene, cameras, objects, out, suffix="_ids")
    result = {
        "images": images,
        "ids": ids,
        "blend": blend.name,
        "device": device,
        "blender_version": bpy.app.version_string,
        "seconds": time.perf_counter() - start,
    }
    (out / "render_result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    log(f"終わりました（{result['seconds']:.1f} 秒）")


if __name__ == "__main__":
    main(sys.argv)
