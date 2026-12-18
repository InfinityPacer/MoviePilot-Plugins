"""助手形象插件中素材包形象的声明、素材包校验与存储接口测试。"""

from __future__ import annotations

import base64
import io
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from PIL import Image

from app.plugins.agentpets import BUILTIN_PREVIEW, AgentPets, require_admin
from app.plugins.agentpets.packs.constants import (
    BUILTIN_PACK_ID,
    BUILTIN_STAGE_PACKS,
    HOST_ACTIONS,
    MAX_PACKS,
    PackError,
)
from app.plugins.agentpets.packs.images import decode_image, sniff_image
from app.plugins.agentpets.packs.schema import codex_pet_version, parse_pack

PLUGIN_ROOT = Path(__file__).parents[3] / "plugins.v3" / "agentpets"
DIST = PLUGIN_ROOT / "frontend" / "dist" / "assets"


def _png(width: int = 64, height: int = 32, fmt: str = "PNG") -> bytes:
    """生成指定格式与尺寸的小图片，用于图片识别和网格校验"""
    buffer = io.BytesIO()
    Image.new("RGBA", (width, height), (255, 128, 0, 255)).save(buffer, format=fmt)
    return buffer.getvalue()


def _data_url(content: bytes, mime: str = "image/png") -> str:
    """将生成图片编码为上传接口使用的 Base64 data URL"""
    return f"data:{mime};base64," + base64.b64encode(content).decode("ascii")


def _pack(**overrides) -> dict:
    """生成最小双帧素材，允许测试显式替换字段制造边界输入"""
    pack = {
        "id": "pixel-dog",
        "name": "像素狗",
        "grid": {"cols": 2, "rows": 1},
        "frames": {"idle": 0, "talk": 1},
        "actions": {"idle": ["idle"], "speaking": {"frames": ["talk", "idle"], "frame_ms": 200, "loop": True}},
        "random_actions": ["wave"],
    }
    pack.update(overrides)
    return pack


def _sprites(plugin: AgentPets) -> list[dict]:
    """只看素材包形象（renderer），小映的声明由 test_stage 覆盖。"""
    return [pet for pet in plugin.get_agent_pets() if pet["mode"] == "renderer"]


def _decode(data_url: str) -> Image.Image:
    """解码接口返回的内嵌图片以核对尺寸、透明度与像素"""
    return Image.open(io.BytesIO(base64.b64decode(data_url.split(",", 1)[1])))


@pytest.fixture
def plugin(tmp_path: Path) -> AgentPets:
    """插件数据存内存字典、数据目录指向临时目录的测试实例。"""
    instance = AgentPets()
    instance.init_plugin({"enabled": True})
    store: dict = {}
    instance.get_data = lambda key=None: store.get(key)
    instance.save_data = lambda key, value: store.__setitem__(key, value)
    instance.get_data_path = lambda: tmp_path
    return instance


def test_builtin_pack_is_valid_and_shipped() -> None:
    """内置放映猫素材包随联邦产物分发，描述可通过校验。"""
    pack = parse_pack((DIST / "packs" / BUILTIN_PACK_ID / "pack.json").read_text(encoding="utf-8"))

    assert pack["name"] == "放映猫"
    assert pack["grid"] == {"cols": 4, "rows": 2}
    assert list(pack["frames"]) == ["idle", "blink", "talk", "think", "jump", "wave", "sleep", "confused"]
    assert set(pack["random_actions"]) <= set(HOST_ACTIONS)
    assert (DIST / "packs" / BUILTIN_PACK_ID / "sheet.webp").is_file()
    assert (DIST / BUILTIN_PREVIEW).is_file()


def test_declares_builtin_pet_by_default(plugin: AgentPets) -> None:
    """未添加素材包时只声明内置素材包，宿主预览与头像使用内嵌图片。"""
    pets = _sprites(plugin)

    assert len(pets) == 1
    assert pets[0]["key"] == BUILTIN_PACK_ID
    assert pets[0]["component"] == "AgentPetSprite"
    assert pets[0]["api_version"] == 1
    assert pets[0]["preview"].startswith("data:image/webp;base64,")
    assert pets[0]["avatar"].startswith("data:image/webp;base64,")
    assert set(pets[0]["random_actions"]) <= set(HOST_ACTIONS)
    assert "bubbles" not in pets[0]


def test_uploaded_pack_is_declared_with_thumbnail_preview(plugin: AgentPets, tmp_path: Path) -> None:
    """上传的素材包声明为独立形象，预览是裁出的 idle 帧 data URL，图片存入数据目录。"""
    response = plugin.api_add_pack(SimpleNamespace(pack=json.dumps(_pack()), image=_data_url(_png())))

    assert response.success, response.message
    assert (tmp_path / "packs" / "pixel-dog.png").is_file()
    pets = _sprites(plugin)
    assert [pet["key"] for pet in pets] == [BUILTIN_PACK_ID, "pixel-dog"]
    assert pets[1]["component"] == "AgentPetSprite"
    assert pets[1]["preview"].startswith("data:image/png;base64,")
    assert _decode(pets[1]["preview"]).size == (32, 32)
    assert pets[1]["avatar"].startswith("data:image/png;base64,")
    assert pets[1]["random_actions"] == ["wave"]


def test_uploaded_avatar_is_a_square_crop_of_the_idle_character(plugin: AgentPets) -> None:
    """上传方式从 idle 帧不透明区域的顶部裁出方形头像。"""
    sheet = Image.new("RGBA", (128, 64), (0, 0, 0, 0))
    sheet.paste((255, 0, 0, 255), (16, 8, 48, 60))  # idle 格里的角色：宽 32、高 52
    sheet.paste((0, 0, 255, 255), (64, 0, 128, 64))  # 第二格整格填满，不应进入头像
    buffer = io.BytesIO()
    sheet.save(buffer, format="PNG")

    assert plugin.api_add_pack(SimpleNamespace(pack=_pack(), image=_data_url(buffer.getvalue()))).success
    avatar = _decode(_sprites(plugin)[1]["avatar"]).convert("RGBA")
    assert avatar.size == (32, 32)
    assert avatar.getpixel((0, 0)) == (255, 0, 0, 255)
    assert avatar.getpixel((31, 31)) == (255, 0, 0, 255)


def test_explicit_avatar_in_pack_json_wins(plugin: AgentPets) -> None:
    """JSON 显式填写的头像优先，上传方式也不再自动裁剪。"""
    avatar = "https://example.com/avatar.png"
    assert plugin.api_add_pack(SimpleNamespace(pack=_pack(avatar=avatar), image=_data_url(_png()))).success
    assert _sprites(plugin)[1]["avatar"] == avatar


def test_pack_api_serves_uploaded_sheet_as_data_url(plugin: AgentPets) -> None:
    """形象组件经实例 API 取回素材包和精灵图。"""
    content = _png()
    plugin.api_add_pack(SimpleNamespace(pack=_pack(), image=_data_url(content)))

    data = plugin.api_pack("pixel-dog").data
    assert data["pack"]["frames"] == {"idle": 0, "talk": 1}
    assert data["sheet_src"] == _data_url(content)
    assert plugin.api_pack(BUILTIN_PACK_ID).data["builtin"] is True
    assert plugin.api_pack("missing").success is False


def test_pack_metadata_reuses_only_the_current_sheet(plugin: AgentPets, monkeypatch) -> None:
    """图片未变时不读图；错误身份或替换图片必须重新返回完整内容。"""
    from app.plugins.agentpets.packs.store import PackStore

    plugin.api_add_pack(SimpleNamespace(pack=_pack(), image=_data_url(_png())))
    first = plugin.api_pack("pixel-dog").data
    original = PackStore.sheet_src
    calls = []

    def read(store, record):
        """记录是否真的读取并编码了完整图片。"""
        calls.append(record["id"])
        return original(store, record)

    monkeypatch.setattr(PackStore, "sheet_src", read)
    assert plugin.api_pack("pixel-dog", first["sheet_revision"]).data["sheet_src"] == ""
    assert calls == []
    assert plugin.api_pack("pixel-dog", "wrong").data["sheet_src"] == first["sheet_src"]
    path = plugin._store().image_path(plugin._store().get("pixel-dog"))
    path.write_bytes(_png(128, 64))
    changed = plugin.api_pack("pixel-dog", first["sheet_revision"]).data
    assert changed["sheet_revision"] != first["sheet_revision"] and changed["sheet_src"]
    assert len(calls) == 2


def test_pack_api_url_mode_omits_base64_and_binary_sheet_endpoint_serves_cached_bytes(
    plugin: AgentPets, monkeypatch
) -> None:
    """渲染侧传 sheet_mode=url 时跳过 Base64 编码，改由 /pack/sheet 输出原始字节、ETag 与 304。"""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.plugins.agentpets.packs.store import PackStore
    from app.sdk.security import verify_resource_token

    content = _png(64, 32)
    plugin.api_add_pack(SimpleNamespace(pack=_pack(), image=_data_url(content)))

    def fail_inline(_store, _record):
        """url 模式下不得读取并编码 Base64 字符串。"""
        raise AssertionError("sheet_mode=url 不应调用 sheet_src 编码 Base64")

    monkeypatch.setattr(PackStore, "sheet_src", fail_inline)
    meta_resp = plugin.api_pack("pixel-dog", sheet_mode="url")
    assert meta_resp.success
    assert meta_resp.data["sheet_src"] == ""
    assert meta_resp.data["sheet_transport"] == "endpoint"
    revision = meta_resp.data["sheet_revision"]
    assert revision

    # 远程 URL 素材包即使传 sheet_mode=url 也保持直接返回外部 URL
    monkeypatch.undo()
    plugin.api_add_pack(SimpleNamespace(pack=_pack(id="remote-dog", sheet="https://example.com/s.png"), image=None))
    remote_resp = plugin.api_pack("remote-dog", sheet_mode="url")
    assert remote_resp.success
    assert remote_resp.data["sheet_src"] == "https://example.com/s.png"
    assert "sheet_transport" not in remote_resp.data

    route = next(item for item in plugin.get_api() if item["path"] == "/pack/sheet")
    assert route["allow_anonymous"] is True
    assert any(getattr(dep, "dependency", None) is verify_resource_token for dep in route["dependencies"])

    app = FastAPI()
    app.add_api_route(route["path"], route["endpoint"], methods=route["methods"], response_class=route["response_class"])
    with TestClient(app) as client:
        versioned = client.get(f"/pack/sheet?key=pixel-dog&v={revision}")
        assert versioned.status_code == 200
        assert versioned.content == content
        assert versioned.headers["content-type"] == "image/png"
        assert versioned.headers["etag"] == f'"{revision}"'
        assert "immutable" in versioned.headers["cache-control"]
        assert versioned.headers["x-content-type-options"] == "nosniff"

        unversioned = client.get("/pack/sheet?key=pixel-dog")
        assert unversioned.status_code == 200
        assert unversioned.headers["cache-control"] == "private, no-cache"

        not_modified = client.get(f"/pack/sheet?key=pixel-dog&v={revision}", headers={"If-None-Match": f'"{revision}"'})
        assert not_modified.status_code == 304
        assert not_modified.content == b""

        weak_not_modified = client.get(
            f"/pack/sheet?key=pixel-dog&v={revision}",
            headers={"If-None-Match": f'W/"{revision}"'},
        )
        assert weak_not_modified.status_code == 304

        assert client.get("/pack/sheet?key=remote-dog").status_code == 404
        assert client.get("/pack/sheet?key=missing").status_code == 404


def test_url_pack_requires_http_sheet(plugin: AgentPets) -> None:
    """不上传图片时 sheet 必须是 http(s) 地址，预览可省略。"""
    bad = plugin.api_add_pack(SimpleNamespace(pack=_pack(sheet="sheet.png"), image=None))
    assert bad.success is False and "http" in bad.message

    good = plugin.api_add_pack(SimpleNamespace(pack=_pack(sheet="https://example.com/s.png"), image=None))
    assert good.success is True
    assert plugin.api_pack("pixel-dog").data["sheet_src"] == "https://example.com/s.png"
    declared = _sprites(plugin)[1]
    assert "preview" not in declared and "avatar" not in declared


def test_url_pack_declares_avatar_only_when_given(plugin: AgentPets) -> None:
    """URL 方式不下载远程图，头像只在 JSON 显式填写时声明。"""
    pack = _pack(sheet="https://example.com/s.png", avatar="data:image/png;base64,AAAA")
    assert plugin.api_add_pack(SimpleNamespace(pack=pack, image=None)).success
    assert _sprites(plugin)[1]["avatar"] == "data:image/png;base64,AAAA"


def test_delete_removes_record_and_image(plugin: AgentPets, tmp_path: Path) -> None:
    """删除素材包同时删除图片；内置素材包不可删除。"""
    plugin.api_add_pack(SimpleNamespace(pack=_pack(), image=_data_url(_png())))

    assert plugin.api_delete_pack(SimpleNamespace(id="pixel-dog")).success is True
    assert not (tmp_path / "packs" / "pixel-dog.png").exists()
    assert [pet["key"] for pet in _sprites(plugin)] == [BUILTIN_PACK_ID]
    assert plugin.api_delete_pack(SimpleNamespace(id=BUILTIN_PACK_ID)).success is False
    assert plugin.api_delete_pack(SimpleNamespace(id="pixel-dog")).success is False


def test_store_rejects_duplicates_reserved_ids_and_overflow(plugin: AgentPets) -> None:
    """ID 不能重复、不能占用内置 ID，数量有上限。"""
    url = "https://example.com/s.png"
    assert plugin.api_add_pack(SimpleNamespace(pack=_pack(sheet=url), image=None)).success
    duplicate = plugin.api_add_pack(SimpleNamespace(pack=_pack(sheet=url), image=None))
    assert duplicate.success is False and "已存在" in duplicate.message
    reserved = plugin.api_add_pack(SimpleNamespace(pack=_pack(id=BUILTIN_PACK_ID, sheet=url), image=None))
    assert reserved.success is False
    stage_key = plugin.api_add_pack(SimpleNamespace(pack=_pack(id="ying", sheet=url), image=None))
    assert stage_key.success is False and "内置形象" in stage_key.message
    for index in range(1, MAX_PACKS):
        plugin.api_add_pack(SimpleNamespace(pack=_pack(id=f"p{index}", sheet=url), image=None))
    overflow = plugin.api_add_pack(SimpleNamespace(pack=_pack(id="last", sheet=url), image=None))
    assert overflow.success is False and str(MAX_PACKS) in overflow.message


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"name": ""}, "name"),
        ({"id": "Bad ID"}, "id"),
        ({"grid": {"cols": 0, "rows": 1}}, "grid.cols"),
        ({"frames": {"talk": 0}}, "idle"),
        ({"frames": {"idle": 2}}, "frames.idle"),
        ({"actions": {"x": ["nope"]}}, "未定义的帧"),
        ({"actions": {"x": {"frames": ["idle"], "frame_ms": 1}}}, "frame_ms"),
        ({"actions": {"x": {"frames": ["idle"], "loop": "yes"}}}, "loop"),
        ({"random_actions": ["dance"]}, "宿主动作名"),
        ({"preview": "javascript:alert(1)"}, "preview"),
        ({"avatar": "file:///etc/passwd"}, "avatar"),
    ],
)
def test_parse_pack_rejects_invalid_structure(overrides: dict, message: str) -> None:
    """素材包结构错误给出可读的中文原因。"""
    with pytest.raises(PackError, match=message):
        parse_pack(_pack(**overrides))


def test_parse_pack_rejects_bad_json_and_oversize() -> None:
    """错误 JSON、超长清单和非对象顶层均给出明确校验错误"""
    with pytest.raises(PackError, match="解析失败"):
        parse_pack("{")
    with pytest.raises(PackError, match="64KB"):
        parse_pack(" " * (64 * 1024 + 1))
    with pytest.raises(PackError, match="顶层"):
        parse_pack("[]")


def test_image_validation_checks_type_size_and_grid(plugin: AgentPets) -> None:
    """按文件头识别类型，拒绝非图片、超限和与网格不匹配的精灵图。"""
    assert sniff_image(_png(fmt="WEBP"))[0] == "image/webp"
    with pytest.raises(PackError, match="PNG"):
        sniff_image(b"<svg></svg>")
    with pytest.raises(PackError, match="4MB"):
        sniff_image(b"\x89PNG\r\n\x1a\n" + b"0" * (4 * 1024 * 1024))
    with pytest.raises(PackError, match="data URL"):
        decode_image("https://example.com/a.png")
    with pytest.raises(PackError, match="base64"):
        decode_image("data:image/png;base64,***")

    uneven = plugin.api_add_pack(SimpleNamespace(pack=_pack(), image=_data_url(_png(width=65))))
    assert uneven.success is False and "整除" in uneven.message
    fake = plugin.api_add_pack(SimpleNamespace(pack=_pack(), image=_data_url(b"\x89PNG\r\n\x1a\nbroken")))
    assert fake.success is False and "无法解码" in fake.message


def test_write_endpoints_require_admin(plugin: AgentPets) -> None:
    """JSON 接口全部要求 Bearer 登录，二进制精灵图接口校验资源 Cookie，写接口额外要求管理员。"""
    from app.sdk.security import verify_resource_token

    routes = {(route["path"], route["methods"][0]): route for route in plugin.get_api()}

    for key, route in routes.items():
        if key == ("/pack/sheet", "GET"):
            assert route.get("allow_anonymous") is True
            assert [dep.dependency for dep in route["dependencies"]] == [verify_resource_token]
        else:
            assert route["auth"] == "bear", key
    assert "dependencies" not in routes[("/packs", "GET")]
    assert "dependencies" not in routes[("/pack", "GET")]
    for key in (("/packs", "POST"), ("/packs/delete", "POST")):
        assert [dep.dependency for dep in routes[key]["dependencies"]] == [require_admin]

    assert require_admin(SimpleNamespace(super_user=True)).super_user is True
    with pytest.raises(HTTPException) as error:
        require_admin(SimpleNamespace(super_user=False))
    assert error.value.status_code == 403


def test_packs_api_lists_builtin_first(plugin: AgentPets) -> None:
    """列表以内置素材开头，并返回用户素材来源和正确帧动作数量"""
    plugin.api_add_pack(SimpleNamespace(pack=_pack(sheet="https://example.com/s.png"), image=None))

    packs = plugin.api_packs().data
    assert [(pack["id"], pack["builtin"], pack["source"]) for pack in packs] == [
        (BUILTIN_PACK_ID, True, "builtin"),
        *((key, True, "builtin") for key in BUILTIN_STAGE_PACKS),
        ("pixel-dog", False, "url"),
    ]
    assert packs[-1]["frame_count"] == 2 and packs[-1]["action_count"] == 2


@pytest.mark.parametrize("version, rows", [("v1", 9), ("v2", 11)])
def test_codex_marker_survives_save_and_registers_stage(plugin: AgentPets, version: str, rows: int) -> None:
    """显式标记持久化后仍进入舞台，停用与重新启用不丢失形象。"""
    raw = _pack(codex_version=version, grid={"cols": 8, "rows": rows}, sheet="https://example.com/s.png")
    response = plugin.api_add_pack(SimpleNamespace(pack=raw, image=None))
    assert response.success, response.message
    assert plugin.get_data("packs")[0]["codex_version"] == version
    plugin.init_plugin({"enabled": False})
    assert plugin.get_state() is False
    plugin.init_plugin({"enabled": True, "scale": 1.25})
    declared = next(pet for pet in plugin.get_agent_pets() if pet["key"] == raw["id"])
    assert declared["mode"] == "stage"
    assert declared["component"] == "AgentPetCodex"
    assert declared["bubbles"] == "host"
    assert "random_actions" not in declared
    assert plugin.api_pack(raw["id"]).data["pack"]["codex_version"] == version
    assert plugin.settings()["scale"] == 1.25


def _legacy_codex_pack() -> dict:
    """读取未显式标记版本的旧 Codex 样本，验证向后兼容识别"""
    return json.loads((Path(__file__).parent / "fixtures" / "legacy-codex-v2.json").read_text(encoding="utf-8"))


def test_legacy_codex_pack_becomes_stage_without_rewriting_saved_data(plugin: AgentPets) -> None:
    """旧精简包没有标记和行走帧，读取时识别，保留已保存动作与素材。"""
    raw = _legacy_codex_pack()
    record = {**raw, "source": "url", "sheet_url": raw["sheet"]}
    plugin.save_data("packs", [record])
    before = json.dumps(plugin.get_data("packs"), sort_keys=True)
    assert codex_pet_version(record) == "v2"
    assert parse_pack(raw)["codex_version"] == "v2"
    declared = next(pet for pet in plugin.get_agent_pets() if pet["key"] == raw["id"])
    assert (declared["mode"], declared["component"]) == ("stage", "AgentPetCodex")
    served = plugin.api_pack(raw["id"]).data["pack"]
    assert served["codex_version"] == "v2"
    assert served["actions"] == record["actions"]
    assert plugin.api_packs().data[-1]["mode"] == "stage"
    assert json.dumps(plugin.get_data("packs"), sort_keys=True) == before


def test_codex_detection_requires_animation_layout_not_just_grid() -> None:
    """同尺寸普通包与动作布局不符的包保持入口外观。"""
    assert codex_pet_version(_pack(grid={"cols": 8, "rows": 11})) is None
    raw = _legacy_codex_pack()
    raw["frames"]["wave-ready"] = 0
    assert codex_pet_version(raw) is None
    assert codex_pet_version({"grid": {"cols": 8, "rows": []}}) is None


@pytest.mark.parametrize("marker, rows", [("v3", 11), ("v1", 11), ("v2", 9), (True, 9)])
def test_codex_marker_must_match_supported_layout(marker, rows: int) -> None:
    """显式版本仅允许受支持字符串且必须与网格行数一致"""
    with pytest.raises(PackError, match="codex_version"):
        parse_pack(_pack(codex_version=marker, grid={"cols": 8, "rows": rows}))
