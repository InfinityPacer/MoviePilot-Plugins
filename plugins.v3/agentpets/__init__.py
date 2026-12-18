"""助手形象：一个插件注册多个 Agent 助手形象的参考实现。

- 小映（key ``ying``）是 stage 模式的全屏角色，插件拥有整个视口图层里的角色：
  拖拽、下落、站在页面元素上、散步和探头都由联邦组件 ``./AgentPet`` 完成。
- 内置逐帧素材与 Codex Pet 素材包由 ``./AgentPetCodex`` 复用小映舞台，支持缩放、拖拽与自主漫游。
- 普通素材包是 renderer 模式的入口外观，共用 ``./AgentPetSprite``；内置放映猫与用户
  素材包各是一个形象，组件按 ``pet.key`` 读取素材包。

宿主保留 Agent 面板、会话、模型和回退；插件只决定形象的外观与动作。
"""

from __future__ import annotations

import base64
import math
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from threading import RLock
from typing import Annotated, Any, Literal

from fastapi import Depends, HTTPException, Query, Request
from fastapi.responses import Response as FastAPIResponse

from app import schemas
from app.plugins import _PluginBase
from app.sdk.logging import logger
from app.sdk.security import verify_resource_token, verify_token

from .frontend_assets import frontend_asset_directory
from .markets.contracts import MarketError, MarketPack, MarketPage, MarketQuery
from .markets.registry import create_market_registry
from .packs.constants import BUILTIN_PACK_ID, BUILTIN_PACK_IDS, BUILTIN_STAGE_PACKS, PackError
from .packs.images import sniff_image, suggest_calibration
from .packs.schema import codex_pet_version, pack_revision, parse_calibration
from .packs.store import PackStore, load_builtin_pack
from .responses import (
    ActivityData, CalibrationValues, EditorData, MappingsData, MarketInfoData,
    MarketItemsData, PackPayload, PackSummaryData, PetSettingsData, SettingsData,
)
from .requests import (
    AddPackRequest,
    CalibrationData,
    DeletePackRequest,
    ImportMarketPackRequest,
    ImportPackRequest,
    RenamePackRequest,
    SaveCalibrationRequest,
    SaveMappingsRequest,
    SaveSettingsRequest,
    SavePetSettingsRequest,
    SaveSharedSettingsRequest,
    SaveDescriptionRequest,
    PackDescriptionData,
)
from .settings import (
    DEFAULT_PEEK_ANGLES, DEFAULT_SETTINGS, PEEK_ANGLE_RANGE, PEEK_EDGES,
    ROAM_MODES, SCALE_RANGE, SPEED_RANGE,
    default_dialogue, parse_dialogue,
)

PLUGIN_DIR = Path(__file__).resolve().parent
DIST_PATH = "frontend/dist/assets"

# 小映的形象 key 写入用户的形象选择（``<plugin_id>:<key>``），改名会让已有选择失效。
STAGE_KEY = "ying"
# 以下图片路径都相对联邦产物目录（remoteEntry.js 所在目录），由构建按原名复制。
STAGE_PREVIEW = "ying/preview.png"
STAGE_AVATAR = "ying/avatar.png"
BUILTIN_PREVIEW = f"packs/{BUILTIN_PACK_ID}/preview.png"
BUILTIN_AVATAR = f"packs/{BUILTIN_PACK_ID}/avatar.png"

@lru_cache(maxsize=16)
def _builtin_image(path: str, size: int) -> str:
    """缓存内置小图的 data URL，供宿主卡片和消息头像直接显示。"""
    from PIL import Image

    try:
        with Image.open(PLUGIN_DIR / DIST_PATH / path) as source:
            image = source.convert("RGBA")
        image.thumbnail((size, size), Image.Resampling.LANCZOS)
        output = BytesIO()
        image.save(output, format="WEBP", quality=85, method=6)
        return "data:image/webp;base64," + base64.b64encode(output.getvalue()).decode("ascii")
    except (OSError, ValueError) as exc:
        # 缺图不影响其他形象注册；保留原路径，插件重载后重新尝试生成。
        logger.warning(f"助手形象：内置图片读取失败，保留原路径 {path}：{exc}")
        return path


def _clamp(value: Any, bounds: tuple[float, float], default: float) -> float:
    """把配置值规整到范围内；非数字或非有限值回落默认值。"""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(number):
        return default
    low, high = bounds
    return round(min(max(number, low), high), 2)


def _etag_matches(header_value: str | None, etag: str) -> bool:
    """判断请求头 If-None-Match 是否命中当前精灵图 ETag。"""
    if not header_value:
        return False
    for raw_tag in header_value.split(","):
        candidate = raw_tag.strip()
        if candidate == "*":
            return True
        if candidate.startswith("W/"):
            candidate = candidate[2:].strip()
        if candidate == etag:
            return True
    return False


def require_admin(payload=Depends(verify_token)):
    """添加和删除素材包会写插件数据目录，只允许管理员调用。"""
    if not payload.super_user:
        raise HTTPException(status_code=403, detail="用户权限不足")
    return payload


class AgentPets(_PluginBase):
    """为 Agent 助手提供小映全屏角色和精灵图素材包两类形象。"""

    plugin_name = "助手形象"
    plugin_desc = "为 Agent 助手换上小映或自定义精灵图形象。"
    plugin_icon = "https://raw.githubusercontent.com/InfinityPacer/MoviePilot-Plugins/main/icons/agentpets.png"
    plugin_version = "0.1.13"
    plugin_author = "InfinityPacer,Kurisu"
    author_url = "https://github.com/z2561221"
    plugin_config_prefix = "agentpets_"
    plugin_order = 60
    auth_level = 1

    def __init__(self):
        """初始化实例设置、内置素材缓存和独立市场注册表，不请求远程市场"""
        super().__init__()
        self._enabled = False
        self._settings = dict(DEFAULT_SETTINGS)
        self._pet_settings: dict[str, dict[str, Any]] = {}
        self._settings_lock = RLock()
        self._builtin_packs: dict[str, dict[str, Any]] = {}
        self._markets = create_market_registry()

    def init_plugin(self, config: dict | None = None):
        """读取启用状态与全屏角色设置，越界值按边界收敛。"""
        config = config or {}
        with self._settings_lock:
            self._enabled = bool(config.get("enabled", False))
            self._load_settings(config)
        logger.info(f"助手形象配置加载完成：enabled={self._enabled} settings={self._settings}")

    def _load_settings(self, config: dict):
        """读取默认值与按 Pet ID 保存的独立参数，不回写旧数据"""
        roam = config.get("roam")
        self._settings = {
            "scale": _clamp(config.get("scale"), SCALE_RANGE, DEFAULT_SETTINGS["scale"]),
            "speed": _clamp(config.get("speed"), SPEED_RANGE, DEFAULT_SETTINGS["speed"]),
            "roam": roam if roam in ROAM_MODES else DEFAULT_SETTINGS["roam"],
            "movement": "fixed" if config.get("movement") == "fixed" else "auto",
        }
        raw = config.get("pet_settings")
        self._pet_settings = {
            key: self._appearance(value, self._settings)
            for key, value in raw.items() if isinstance(key, str) and isinstance(value, dict)
        } if isinstance(raw, dict) else {}

    @staticmethod
    def _appearance(value: dict, defaults: dict) -> dict[str, Any]:
        """规整独立参数；缺省角度和台词不增加旧配置字段"""
        result = {name: _clamp(value.get(name), bounds, defaults[name])
                  for name, bounds in (("scale", SCALE_RANGE), ("speed", SPEED_RANGE))}
        raw = value.get("peek_angles")
        raw = raw if isinstance(raw, dict) else {}
        angles = {edge: _clamp(raw.get(edge), PEEK_ANGLE_RANGE, DEFAULT_PEEK_ANGLES[edge]) for edge in PEEK_EDGES}
        if any(angle != DEFAULT_PEEK_ANGLES[edge] for edge, angle in angles.items()):
            result["peek_angles"] = angles
        dialogue = parse_dialogue(value.get("dialogue"))
        if dialogue is not None:
            result["dialogue"] = dialogue
        return result

    def _is_stage_pet(self, key: str) -> bool:
        """只允许当前存在的舞台形象使用独立活动设置"""
        if key == STAGE_KEY or key in BUILTIN_STAGE_PACKS:
            return True
        record = self._store().get(key)
        return bool(record and codex_pet_version(record))

    def get_state(self) -> bool:
        """返回插件启用状态，供宿主决定是否注册形象"""
        return self._enabled

    @staticmethod
    def get_render_mode():
        """所有页面与三类形象共用内容寻址的联邦资源目录。"""
        return "vue", frontend_asset_directory(PLUGIN_DIR)

    @staticmethod
    def get_command() -> list[dict[str, Any]]:
        """本插件不注册消息命令，返回空命令列表"""
        return []

    def _store(self) -> PackStore:
        """使用当前插件实例的数据回调与数据路径创建存储门面"""
        return PackStore(self.get_data, self.save_data, self.get_data_path())

    def builtin_pack(self, key: str = BUILTIN_PACK_ID) -> dict[str, Any]:
        """内置素材包只从构建目录读取，不写入用户素材存储。"""
        if key not in self._builtin_packs:
            try:
                self._builtin_packs[key] = load_builtin_pack(PLUGIN_DIR / DIST_PATH, key)
            except (OSError, PackError) as exc:
                logger.warning(f"助手形象：内置素材包读取失败：{exc}")
                return {"id": key, "name": BUILTIN_STAGE_PACKS.get(key, "放映猫"), "description": "", "random_actions": []}
        return self._builtin_packs[key]

    def get_agent_pets(self) -> list[dict[str, Any]]:
        """一个插件注册多个形象：小映、内置素材包、每个用户素材包各一项，key 在插件内唯一。"""
        pets = [
            {
                "key": STAGE_KEY,
                "name": "小映",
                "description": "原创 Q 版看板娘，可拖拽，会站在页面元素上散步",
                "mode": "stage",
                "component": "AgentPet",
                "api_version": 1,
                "preview": _builtin_image(STAGE_PREVIEW, 320),
                "avatar": _builtin_image(STAGE_AVATAR, 128),
                "bubbles": "host",
            },
            self._sprite_pet(
                BUILTIN_PACK_ID, self.builtin_pack(),
                _builtin_image(BUILTIN_PREVIEW, 320), _builtin_image(BUILTIN_AVATAR, 128),
            ),
        ]
        for key in BUILTIN_STAGE_PACKS:
            pets.append(self._sprite_pet(
                key, self.builtin_pack(key),
                _builtin_image(f"packs/{key}/preview.png", 320), _builtin_image(f"packs/{key}/avatar.png", 128),
            ))
        for record in self._store().list():
            pets.append(
                self._sprite_pet(record["id"], record, record.get("preview") or None, record.get("avatar") or None)
            )
        return pets

    @staticmethod
    def _sprite_pet(key: str, pack: dict[str, Any], preview: str | None, avatar: str | None) -> dict[str, Any]:
        """内置逐帧 Pet 与 Codex Pet 进入舞台；普通素材包保留入口外观。"""
        stage = key in BUILTIN_STAGE_PACKS or codex_pet_version(pack) is not None
        item: dict[str, Any] = {
            "key": key,
            "name": pack["name"],
            "description": pack.get("description") or "",
            "mode": "stage" if stage else "renderer",
            "component": "AgentPetCodex" if stage else "AgentPetSprite",
            "api_version": 1,
        }
        if preview:
            item["preview"] = preview
        if avatar:
            item["avatar"] = avatar
        if stage:
            item["bubbles"] = "host"
        elif pack.get("random_actions"):
            item["random_actions"] = list(pack["random_actions"])
        return item

    def settings(self, key: str | None = None) -> dict[str, Any]:
        """旧值作为默认；指定 Pet 覆盖独立大小、速度与偷看角度。"""
        with self._settings_lock:
            return {**self._settings, **self._appearance(self._pet_settings.get(key, {}), self._settings)}

    def api_settings(self, key: str | None = None) -> schemas.Response[SettingsData]:
        """读取指定 Pet 的有效设置；不支持的入口形象和失效 ID 明确失败"""
        if key is not None and not self._is_stage_pet(key):
            return schemas.Response[SettingsData](success=False, message="此 Pet 不支持独立活动设置或已不存在")
        return schemas.Response[SettingsData](success=True, data=self.settings(key))

    def api_editor(self) -> schemas.Response[EditorData]:
        """编辑页只取得必要的状态与形象，不暴露其他配置。"""
        pets = [
            {
                "key": pet["key"],
                "name": pet["name"],
                "description": pet.get("description", ""),
                "mode": pet["mode"],
                "preview": pet.get("avatar") or pet.get("preview") or "",
                "builtin": pet["key"] in (STAGE_KEY, *BUILTIN_PACK_IDS),
            }
            for pet in self.get_agent_pets()
        ]
        return schemas.Response[EditorData](success=True, data={
            "enabled": self._enabled, "settings": self.settings(), "pets": pets,
            "pet_settings": {pet["key"]: self._appearance(self.settings(pet["key"]), self._settings)
                             for pet in pets if pet["mode"] == "stage"},
        })

    def _persist_settings(self, config: dict, changes: dict):
        """合并局部配置，确认保存与完整回读后才更新运行态"""
        config.update(changes)
        if self.update_config(config) is False:
            return schemas.Response(success=False, message="活动设置保存失败，请重试")
        persisted = self.get_config() or {}
        if any(persisted.get(key) != value for key, value in changes.items()):
            return schemas.Response(success=False, message="活动设置回读不一致，请刷新后核对")
        self._load_settings(persisted)
        return None

    def api_save_settings(self, request: SaveSettingsRequest) -> schemas.Response[SettingsData]:
        """兼容旧客户端的默认设置保存；保留每只 Pet 的独立值。"""
        with self._settings_lock:
            try:
                config = dict(self.get_config() or {})
                values = request.model_dump()
                values.update(self._appearance(values, self._settings))
                if "movement" not in request.model_fields_set:
                    values["movement"] = "fixed" if config.get("movement") == "fixed" else "auto"
                failure = self._persist_settings(config, values)
                if failure is not None:
                    return schemas.Response[SettingsData](success=False, message=failure.message)
                return schemas.Response[SettingsData](success=True, data=self.settings())
            except (OSError, RuntimeError, ValueError):
                logger.error("助手形象：保存默认活动设置失败")
                return schemas.Response[SettingsData](success=False, message="活动设置保存失败，请刷新后核对")

    def api_save_pet_settings(self, request: SavePetSettingsRequest) -> schemas.Response[PetSettingsData]:
        """核对单只 Pet 的旧值后保存独立参数，旧客户端不覆盖角度或台词"""
        with self._settings_lock:
            try:
                if not self._is_stage_pet(request.key):
                    return schemas.Response[PetSettingsData](success=False, message="此 Pet 不支持独立活动设置或已不存在")
                config = dict(self.get_config() or {})
                defaults = self._appearance(config, DEFAULT_SETTINGS)
                raw = config.get("pet_settings")
                overrides = dict(raw) if isinstance(raw, dict) else {}
                existing = overrides.get(request.key)
                current = self._appearance(existing if isinstance(existing, dict) else {}, defaults)
                expected = self._appearance(request.expected.model_dump(exclude_none=True), defaults)
                compared = dict(current)
                for field in ("peek_angles", "dialogue"):
                    if getattr(request, field) is None:
                        compared.pop(field, None)
                        expected.pop(field, None)
                if request.dialogue is not None:
                    compared.setdefault("dialogue", default_dialogue(request.key))
                if compared != expected:
                    return schemas.Response[PetSettingsData](success=False, message="此 Pet 的大小、速度、偷看角度或台词已在其他页面更改，请刷新后核对")
                values = self._appearance(request.model_dump(exclude_none=True), defaults)
                for field in ("peek_angles", "dialogue"):
                    if getattr(request, field) is None and field in current:
                        values[field] = current[field]
                opaque = {k: v for k, v in existing.items()
                          if k not in ("scale", "speed", "peek_angles", "dialogue")} if isinstance(existing, dict) else {}
                overrides[request.key] = {**opaque, **values}
                failure = self._persist_settings(config, {"pet_settings": overrides})
                if failure is not None:
                    return schemas.Response[PetSettingsData](success=False, message=failure.message)
                return schemas.Response[PetSettingsData](success=True, data={"key": request.key, **values})
            except (OSError, RuntimeError, ValueError):
                logger.error("助手形象：保存 Pet 独立活动设置失败")
                return schemas.Response[PetSettingsData](success=False, message="Pet 活动设置保存失败，请刷新后核对")

    def api_save_shared_settings(self, request: SaveSharedSettingsRequest) -> schemas.Response[ActivityData]:
        """核对旧值后仅更新共享活动方式与范围，保留独立大小和速度"""
        with self._settings_lock:
            try:
                config = dict(self.get_config() or {})
                current = {
                    "roam": config.get("roam") if config.get("roam") in ROAM_MODES else DEFAULT_SETTINGS["roam"],
                    "movement": "fixed" if config.get("movement") == "fixed" else "auto",
                }
                if current != request.expected.model_dump():
                    return schemas.Response[ActivityData](success=False, message="共享活动方式或范围已在其他页面更改，请刷新后核对")
                values = request.model_dump(exclude={"expected"})
                failure = self._persist_settings(config, values)
                if failure is not None:
                    return schemas.Response[ActivityData](success=False, message=failure.message)
                return schemas.Response[ActivityData](success=True, data=values)
            except (OSError, RuntimeError, ValueError):
                logger.error("助手形象：保存共享活动设置失败")
                return schemas.Response[ActivityData](success=False, message="共享活动设置保存失败，请刷新后核对")

    @staticmethod
    def _summary(record: dict[str, Any], builtin: bool = False) -> dict[str, Any]:
        """生成素材管理摘要，包含运行模式、修订号和映射校准状态"""
        return {
            "id": record["id"],
            "name": record["name"],
            "description": record.get("description") or "",
            "builtin": builtin,
            "mode": "stage" if record["id"] in BUILTIN_STAGE_PACKS or codex_pet_version(record) else "renderer",
            "source": "builtin" if builtin else record.get("source", ""),
            "preview": f"packs/{record['id']}/preview.png" if builtin else record.get("preview", ""),
            "grid": record.get("grid"),
            "frame_count": len(record.get("frames") or {}),
            "action_count": len(record.get("actions") or {}),
            "revision": pack_revision(record),
            "mapping_count": len(record.get("action_mappings") or {}),
            "calibrated": parse_calibration(record.get("calibration")) != parse_calibration(),
        }

    def api_packs(self) -> schemas.Response[list[PackSummaryData]]:
        """素材包列表，内置在前。"""
        packs = [self._summary(self.builtin_pack(key), builtin=True) for key in BUILTIN_PACK_IDS]
        packs += [self._summary(record) for record in self._store().list()]
        return schemas.Response[list[PackSummaryData]](success=True, data=packs)

    def api_pack(
        self,
        key: str = BUILTIN_PACK_ID,
        known_sheet: str | None = None,
        sheet_mode: Literal["inline", "url"] = "inline",
    ) -> schemas.Response[PackPayload]:
        """素材包组件读取的完整素材包；内置精灵图走联邦产物，上传图支持内联或独立二进制端点。"""
        if key in BUILTIN_PACK_IDS:
            calibration = self.api_builtin_calibration(key)
            if not calibration.success:
                return schemas.Response[PackPayload](success=False, message=calibration.message)
            pack = {**self.builtin_pack(key), "calibration": calibration.data.calibration}
            return schemas.Response[PackPayload](success=True, data={"pack": pack, "builtin": True, "sheet_src": ""})
        store = self._store()
        record = store.get(key)
        if not record:
            return schemas.Response[PackPayload](success=False, message=f"素材包 {key} 不存在")
        is_url_source = record.get("source") == "url"
        sheet_transport: Literal["inline", "endpoint"] = "inline"
        try:
            sheet_revision = store.sheet_revision(record)
            if sheet_mode == "url" and not is_url_source:
                # 仅返回修订号与端点标记，避免把数 MB Base64 塞进 JSON 穿过移动端原生桥接。
                sheet_src = ""
                sheet_transport = "endpoint"
            else:
                sheet_src = "" if known_sheet and known_sheet == sheet_revision else store.sheet_src(record)
        except PackError as exc:
            return schemas.Response[PackPayload](success=False, message=str(exc))
        pack = {name: record.get(name) for name in ("id", "name", "description", "grid", "frames", "actions", "random_actions")}
        pack["preview"] = record.get("preview", "")
        pack["avatar"] = record.get("avatar", "")
        pack["action_mappings"] = record.get("action_mappings", {})
        pack["calibration"] = parse_calibration(record.get("calibration"))
        version = codex_pet_version(record)
        if version:
            pack["codex_version"] = version
        payload: PackPayload = {
            "pack": pack,
            "builtin": False,
            "sheet_src": sheet_src,
            "sheet_revision": sheet_revision,
        }
        if sheet_transport == "endpoint":
            payload["sheet_transport"] = "endpoint"
        return schemas.Response[PackPayload](success=True, data=payload)

    def api_pack_sheet(
        self,
        request: Request,
        key: str = Query(..., min_length=1),
        v: str | None = None,
    ) -> FastAPIResponse:
        """按原始二进制字节输出已上传精灵图，配合 ETag 与版本化强缓存减少移动端解码与传输开销。"""
        store = self._store()
        record = store.get(key)
        if not record or record.get("source") == "url":
            raise HTTPException(status_code=404, detail=f"素材包 {key} 精灵图不存在")
        try:
            revision = store.sheet_revision(record)
        except PackError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        etag = f'"{revision}"'
        cache_control = "private, max-age=31536000, immutable" if v and v == revision else "private, no-cache"
        headers = {
            "ETag": etag,
            "Cache-Control": cache_control,
            "X-Content-Type-Options": "nosniff",
        }
        if _etag_matches(request.headers.get("if-none-match"), etag):
            return FastAPIResponse(status_code=304, headers=headers)
        try:
            content, mime = store.sheet_bytes(record)
        except PackError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return FastAPIResponse(content=content, media_type=mime, headers=headers)

    def api_add_pack(self, request: AddPackRequest) -> schemas.Response[PackSummaryData]:
        """校验并新增素材包，持久化失败返回失败且保全被引用图片"""
        try:
            record = self._store().add(request.pack, request.image)
        except PackError as exc:
            return schemas.Response[PackSummaryData](success=False, message=str(exc))
        except (OSError, RuntimeError):
            logger.error("助手形象：添加素材包失败")
            return schemas.Response[PackSummaryData](success=False, message="添加素材包失败，请刷新核对后重试")
        logger.info(f"助手形象：已添加素材包 {record['id']}（{record['source']}）")
        return schemas.Response[PackSummaryData](success=True, data=self._summary(record))

    def api_import_pack(self, request: ImportPackRequest) -> schemas.Response[PackSummaryData]:
        """导入新增、副本或核对修订号后的覆盖素材，返回本地摘要"""
        try:
            record = self._store().import_pack(request.pack, request.image, request.mode, request.expected_revision)
            return schemas.Response[PackSummaryData](success=True, data=self._summary(record))
        except (PackError, OSError, RuntimeError) as exc:
            return schemas.Response[PackSummaryData](success=False, message=str(exc))

    def api_markets(self) -> schemas.Response[list[MarketInfoData]]:
        """列出已接入的在线市场；未注册适配器时返回空列表"""
        return schemas.Response[list[MarketInfoData]](success=True, data=[info.model_dump(mode="json") for info in self._markets.list()])

    def api_market_items(
        self,
        market_id: Annotated[str, Query(pattern=r"^[a-z0-9_-]{1,32}$")],
        keyword: Annotated[str, Query(max_length=200)] = "",
        page: Annotated[int, Query(ge=1, le=10000)] = 1,
        page_size: Annotated[int, Query(ge=1, le=50)] = 20,
    ) -> schemas.Response[MarketItemsData]:
        """分页浏览或搜索单个已注册市场；适配器负责把上游分页转换为统一结果"""
        try:
            adapter = self._markets.get(market_id)
            query = MarketQuery(keyword=keyword, page=page, page_size=page_size)
            result = MarketPage.model_validate(adapter.search(query))
            if len(result.items) > query.page_size:
                raise MarketError("市场返回的形象数量超过请求上限")
            return schemas.Response[MarketItemsData](success=True, data={
                "market_id": market_id, "page": query.page, "page_size": query.page_size,
                **result.model_dump(mode="json"),
            })
        except MarketError as exc:
            return schemas.Response[MarketItemsData](success=False, message=str(exc))
        except (OSError, RuntimeError, ValueError):
            logger.error("助手形象：形象市场查询失败", exc_info=True)
            return schemas.Response[MarketItemsData](success=False, message="形象市场查询失败，请稍后重试或查看插件日志")

    def api_import_market_pack(self, request: ImportMarketPackRequest) -> schemas.Response[PackSummaryData]:
        """获取市场素材并复用完整包导入校验；请求不能指定任意下载 URL 或本地路径"""
        try:
            adapter = self._markets.get(request.market_id)
            material = MarketPack.model_validate(adapter.fetch(request.item_id))
            mime, _ = sniff_image(material.image)
            image = f"data:{mime};base64," + base64.b64encode(material.image).decode("ascii")
            return self.api_import_pack(ImportPackRequest(pack=material.pack, image=image, mode=request.mode))
        except (MarketError, PackError) as exc:
            return schemas.Response[PackSummaryData](success=False, message=str(exc))
        except (OSError, RuntimeError, ValueError):
            logger.error("助手形象：市场素材导入失败", exc_info=True)
            return schemas.Response[PackSummaryData](success=False, message="市场素材导入失败，请稍后重试或查看插件日志")

    def api_rename_pack(self, request: RenamePackRequest) -> schemas.Response[PackSummaryData]:
        """核对原名称后改名并返回最新摘要，冲突时拒绝覆盖"""
        try:
            record = self._store().update(request.id, name=request.name, expected_name=request.expected_name)
        except (PackError, OSError, RuntimeError) as exc:
            return schemas.Response[PackSummaryData](success=False, message=str(exc))
        return schemas.Response[PackSummaryData](success=True, data=self._summary(record))

    def api_save_mappings(self, request: SaveMappingsRequest) -> schemas.Response[MappingsData]:
        """核对旧映射后保存并回读，空映射恢复素材默认动作"""
        try:
            record = self._store().update(request.id, mappings=request.mappings,
                                         expected_mappings=request.expected_mappings)
        except (PackError, OSError, RuntimeError) as exc:
            return schemas.Response[MappingsData](success=False, message=str(exc))
        return schemas.Response[MappingsData](success=True, data={"id": record["id"], "mappings": record.get("action_mappings", {})})

    def api_save_description(self, request: SaveDescriptionRequest):
        """核对旧备注后局部保存，失败不报告成功或覆盖其他素材字段"""
        try:
            record = self._store().update(request.id, description=request.description,
                                         expected_description=request.expected_description)
        except (PackError, OSError, RuntimeError) as exc:
            return schemas.Response[PackDescriptionData](success=False, message=str(exc))
        return schemas.Response[PackDescriptionData](
            success=True, data=PackDescriptionData(id=record["id"], description=record["description"]))

    def _builtin_default_calibration(self, key: str) -> dict[str, float | None]:
        """内置标定来自原始素材；小映复用逐帧舞台的初始眼位。"""
        if key == STAGE_KEY:
            return parse_calibration({"eye_x": 0.5, "eye_y": 0.38})
        if key not in BUILTIN_PACK_IDS:
            raise PackError("此内置形象不存在")
        return parse_calibration(self.builtin_pack(key).get("calibration"))

    def _builtin_calibration(self, key: str, config: dict) -> dict[str, float | None]:
        """只叠加当前实例的校准，不改共享内置素材缓存。"""
        default = self._builtin_default_calibration(key)
        overrides = config.get("builtin_calibrations")
        if not isinstance(overrides, dict) or key not in overrides:
            return default
        return parse_calibration(overrides[key])

    def api_builtin_calibration(self, key: str):
        """轻量读取内置校准；不传输图片，也不创建默认配置。"""
        with self._settings_lock:
            try:
                value = self._builtin_calibration(key, self.get_config() or {})
                return schemas.Response[CalibrationData](
                    success=True, data=CalibrationData(id=key, calibration=value))
            except (PackError, OSError, RuntimeError) as exc:
                return schemas.Response[CalibrationData](success=False, message=str(exc))

    def _save_builtin_calibration(self, request: SaveCalibrationRequest):
        """核对最新旧值，按稳定 ID 保存覆盖；默认值移除该 Pet 的覆盖。"""
        with self._settings_lock:
            config = dict(self.get_config() or {})
            current = self._builtin_calibration(request.id, config)
            if current != parse_calibration(request.expected_calibration):
                raise PackError("显示校准已在其他页面更改，请刷新后重试")
            value = parse_calibration(request.calibration)
            if current != value:
                raw = config.get("builtin_calibrations")
                overrides = dict(raw) if isinstance(raw, dict) else {}
                if value == self._builtin_default_calibration(request.id):
                    overrides.pop(request.id, None)
                else:
                    overrides[request.id] = value
                failure = self._persist_settings(config, {"builtin_calibrations": overrides})
                if failure is not None:
                    raise PackError("内置校准保存或回读失败，请刷新后核对")
            return schemas.Response[CalibrationData](
                success=True, data=CalibrationData(id=request.id, calibration=value))

    def api_save_calibration(self, request: SaveCalibrationRequest):
        """核对旧校准后保存并回读，不修改原始精灵图或动作"""
        try:
            if request.id in (STAGE_KEY, *BUILTIN_PACK_IDS):
                return self._save_builtin_calibration(request)
            record = self._store().calibrate(request.id, request.calibration, request.expected_calibration)
            return schemas.Response[CalibrationData](
                success=True, data=CalibrationData(id=record["id"], calibration=record["calibration"]))
        except (PackError, OSError, RuntimeError) as exc:
            return schemas.Response[CalibrationData](success=False, message=str(exc))

    def api_suggest_calibration(self, key: str) -> schemas.Response[CalibrationValues]:
        """读取已上传图片生成校准建议，不保存草稿或下载 URL 素材"""
        try:
            store = self._store()
            record = store.get(key)
            path = store.image_path(record) if record else None
            if not record or not path:
                raise PackError("自动识别需要已上传的图片；此素材仍可手动校准")
            return schemas.Response[CalibrationValues](success=True, data=suggest_calibration(path.read_bytes(), record))
        except (PackError, OSError, RuntimeError) as exc:
            return schemas.Response[CalibrationValues](success=False, message=str(exc))

    def api_delete_pack(self, request: DeletePackRequest) -> schemas.Response[None]:
        """拒绝删除内置素材，先确认记录移除再回收图片并返回操作结果"""
        if request.id in BUILTIN_PACK_IDS:
            return schemas.Response[None](success=False, message="内置素材包不能删除")
        try:
            if not self._store().remove(request.id):
                return schemas.Response[None](success=False, message=f"素材包 {request.id} 不存在")
        except PackError as exc:
            return schemas.Response[None](success=False, message=str(exc))
        except (OSError, RuntimeError):
            logger.error("助手形象：删除素材包失败")
            return schemas.Response[None](success=False, message="删除素材包失败，请刷新核对后重试")
        logger.info(f"助手形象：已删除素材包 {request.id}")
        return schemas.Response[None](success=True)

    def get_api(self) -> list[dict[str, Any]]:
        """形象对所有登录用户显示，读取接口只要求登录；素材包写接口额外要求管理员。"""
        admin = [Depends(require_admin)]
        return [
            {
                "path": "/settings/pet", "endpoint": self.api_save_pet_settings, "methods": ["POST"],
                "auth": "bear", "dependencies": list(admin), "summary": "保存单只 Pet 的大小和速度",
                "response_model": schemas.Response[PetSettingsData],
            },
            {
                "path": "/settings/shared", "endpoint": self.api_save_shared_settings, "methods": ["POST"],
                "auth": "bear", "dependencies": list(admin), "summary": "保存共享活动方式和范围",
                "response_model": schemas.Response[ActivityData],
            },
            {
                "path": "/markets", "endpoint": self.api_markets, "methods": ["GET"],
                "auth": "bear", "summary": "已接入的在线形象市场",
                "response_model": schemas.Response[list[MarketInfoData]],
            },
            {
                "path": "/markets/items", "endpoint": self.api_market_items, "methods": ["GET"],
                "auth": "bear", "summary": "分页搜索市场形象",
                "response_model": schemas.Response[MarketItemsData],
            },
            {
                "path": "/markets/import", "endpoint": self.api_import_market_pack, "methods": ["POST"],
                "auth": "bear", "dependencies": list(admin), "summary": "导入在线市场形象",
                "response_model": schemas.Response[PackSummaryData],
            },
            {
                "path": "/packs/import", "endpoint": self.api_import_pack, "methods": ["POST"],
                "auth": "bear", "dependencies": list(admin), "summary": "导入或更新完整素材包",
                "response_model": schemas.Response[PackSummaryData],
            },
            {
                "path": "/packs/calibration", "endpoint": self.api_builtin_calibration, "methods": ["GET"],
                "auth": "bear", "summary": "读取内置形象显示校准",
                "response_model": schemas.Response[CalibrationData],
            },
            {
                "path": "/packs/calibration", "endpoint": self.api_save_calibration, "methods": ["POST"],
                "auth": "bear", "dependencies": list(admin), "summary": "保存素材显示校准",
                "response_model": schemas.Response[CalibrationData],
            },
            {
                "path": "/packs/calibration/suggest", "endpoint": self.api_suggest_calibration, "methods": ["GET"],
                "auth": "bear", "summary": "读取显示校准建议",
                "response_model": schemas.Response[CalibrationValues],
            },
            {
                "path": "/packs/rename", "endpoint": self.api_rename_pack, "methods": ["POST"],
                "auth": "bear", "dependencies": list(admin), "summary": "重命名导入的 Codex Pet",
                "response_model": schemas.Response[PackSummaryData],
            },
            {
                "path": "/packs/mappings", "endpoint": self.api_save_mappings, "methods": ["POST"],
                "auth": "bear", "dependencies": list(admin), "summary": "保存 Codex Pet 动作映射",
                "response_model": schemas.Response[MappingsData],
            },
            {
                "path": "/packs/description", "endpoint": self.api_save_description, "methods": ["POST"],
                "auth": "bear", "dependencies": list(admin), "summary": "保存导入 Codex Pet 的备注",
                "response_model": schemas.Response[PackDescriptionData],
            },
            {
                "path": "/editor",
                "endpoint": self.api_editor,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "读取形象编辑页",
                "response_model": schemas.Response[EditorData],
            },
            {
                "path": "/settings",
                "endpoint": self.api_save_settings,
                "methods": ["POST"],
                "auth": "bear",
                "dependencies": list(admin),
                "summary": "保存全屏角色活动设置",
                "response_model": schemas.Response[SettingsData],
            },
            {
                "path": "/settings",
                "endpoint": self.api_settings,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "读取全屏角色设置",
                "response_model": schemas.Response[SettingsData],
            },
            {
                "path": "/packs",
                "endpoint": self.api_packs,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "素材包列表",
                "response_model": schemas.Response[list[PackSummaryData]],
            },
            {
                "path": "/pack",
                "endpoint": self.api_pack,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "读取素材包与精灵图",
                "response_model": schemas.Response[PackPayload],
            },
            {
                "path": "/pack/sheet",
                "endpoint": self.api_pack_sheet,
                "methods": ["GET"],
                "allow_anonymous": True,
                "dependencies": [Depends(verify_resource_token)],
                "summary": "读取素材包精灵图二进制文件",
                "response_class": FastAPIResponse,
            },
            {
                "path": "/packs",
                "endpoint": self.api_add_pack,
                "methods": ["POST"],
                "auth": "bear",
                "dependencies": list(admin),
                "summary": "添加素材包",
                "response_model": schemas.Response[PackSummaryData],
            },
            {
                "path": "/packs/delete",
                "endpoint": self.api_delete_pack,
                "methods": ["POST"],
                "auth": "bear",
                "dependencies": list(admin),
                "summary": "删除素材包",
                "response_model": schemas.Response[None],
            },
        ]

    def get_form(self):
        """表单由联邦配置页承担，这里只给出默认值；素材包存于插件数据，不进入配置。"""
        return [], {"enabled": False, **DEFAULT_SETTINGS}

    def get_page(self):
        """详情页由联邦组件 ``./Page`` 提供形象调整、实时预览与应用，返回值不被使用。"""
        return None

    def stop_service(self):
        """没有常驻服务；请求线程自行结算，不可中断的宿主 I/O 仍占有界名额。"""
        pass
