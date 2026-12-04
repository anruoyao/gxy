import json
import logging
from pathlib import Path
from typing import Any, Optional
import sys

logger = logging.getLogger(__name__)

# ======================
# 根目录 & planInfo 路径
# ======================
if getattr(sys, 'frozen', False):
    # 打包 exe 后
    BASE_DIR = Path(sys.executable).resolve().parent
else:
    # 源码运行
    BASE_DIR = Path(__file__).resolve().parent.parent

USER_DIR = BASE_DIR / "user"
USER_DIR.mkdir(parents=True, exist_ok=True)  # 不存在则自动创建

PLAN_INFO_PATH = USER_DIR / "planInfo.json"


class PlanInfoManager:
    """
    管理 planInfo.json：
    - 支持多用户（数组格式，按用户索引隔离）
    - 兼容旧版单用户对象格式 {"planInfo": {...}}
    - 加载到缓存
    - 提供任意字段访问（大小写不敏感）
    - 更新缓存并写回文件
    """
    _planinfo_cache: list | None = None
    _current_user_index: int = 0

    @classmethod
    def _lower_keys(cls, d: dict) -> dict:
        """递归将字典键转换为小写"""
        new_d = {}
        for k, v in d.items():
            if isinstance(v, dict):
                v = cls._lower_keys(v)
            new_d[k.lower()] = v
        return new_d

    @classmethod
    def _load_from_file(cls) -> Optional[list]:
        """从文件读取 planInfo，统一转为按用户索引存放的数组"""
        if not PLAN_INFO_PATH.exists():
            logger.warning(f"planInfo.json 不存在: {PLAN_INFO_PATH.resolve()}")
            return None
        try:
            with open(PLAN_INFO_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)

            # 新格式：[{"planInfo": {...}}, ...]
            if isinstance(data, list):
                items = []
                for item in data:
                    if isinstance(item, dict) and isinstance(item.get("planInfo"), dict):
                        items.append({"planInfo": cls._lower_keys(item["planInfo"])})
                    else:
                        items.append({})
                return items

            # 旧格式：{"planInfo": {...}}，自动迁移为第 1 个用户
            if isinstance(data, dict) and isinstance(data.get("planInfo"), dict):
                return [{"planInfo": cls._lower_keys(data["planInfo"])}]

            return None
        except Exception as e:
            logger.error(f"读取 planInfo.json 失败: {e}")
            return None

    @classmethod
    def load(cls) -> Optional[list]:
        """获取缓存中的 planInfo 列表，如果没有缓存则从文件加载"""
        if cls._planinfo_cache is not None:
            return cls._planinfo_cache
        cls._planinfo_cache = cls._load_from_file()
        return cls._planinfo_cache

    @classmethod
    def set_current_user(cls, index: int):
        """设置当前操作的用户索引"""
        cls._current_user_index = index

    @classmethod
    def get_current_planinfo(cls) -> Optional[dict]:
        """获取当前用户的 planInfo"""
        data = cls.load()
        if not data:
            return None
        if isinstance(data, list):
            if 0 <= cls._current_user_index < len(data):
                item = data[cls._current_user_index]
                return item.get("planInfo") if isinstance(item, dict) else None
            return None
        # 兜底兼容缓存中的旧格式
        return data.get("planInfo") if isinstance(data, dict) else None

    @classmethod
    def set_planinfo(cls, planinfo: dict):
        """更新当前用户的 planInfo 并写回文件"""
        cache = cls.load()
        if not isinstance(cache, list):
            # 兼容旧格式缓存：保留第 1 个用户的数据
            cache = [cache] if isinstance(cache, dict) and cache.get("planInfo") else []

        # 确保数组长度足够，按索引写入当前用户
        while len(cache) <= cls._current_user_index:
            cache.append({})
        cache[cls._current_user_index] = {"planInfo": cls._lower_keys(planinfo)}
        cls._planinfo_cache = cache

        try:
            PLAN_INFO_PATH.parent.mkdir(parents=True, exist_ok=True)
            with open(PLAN_INFO_PATH, "w", encoding="utf-8") as f:
                json.dump(cache, f, ensure_ascii=False, indent=4)
            logger.info(f"planInfo.json 已更新: {PLAN_INFO_PATH.resolve()}")
        except Exception as e:
            logger.error(f"写入 planInfo.json 失败: {e}")

    @classmethod
    def get(cls, *keys: str, default: Any = None) -> Any:
        """
        通用访问方法，大小写不敏感
        支持嵌套 key，例如：
            get("planPaper", "dayPaperNum") -> 5
        """
        planinfo = cls.get_current_planinfo()
        if not planinfo:
            return default
        data = planinfo
        for key in keys:
            key_lower = key.lower()
            if isinstance(data, dict) and key_lower in data:
                data = data[key_lower]
            else:
                return default
        return data

    @classmethod
    def get_plan_id(cls) -> Optional[str]:
        """获取当前用户的 planId"""
        return cls.get("planId")
