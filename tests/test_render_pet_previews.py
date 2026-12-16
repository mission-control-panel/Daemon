def test_render_one_emotion_png(tmp_path):
    import importlib.util, pathlib
    spec = importlib.util.spec_from_file_location("render_pet_previews", pathlib.Path("scripts/render_pet_previews.py"))
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    out = mod.render_case(tmp_path, "emotion", "anger")  # exact helper name/shape is executor's, keep this contract
    assert out.exists() and out.stat().st_size > 0
