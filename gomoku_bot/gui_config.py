"""GUI 配置的默认值、校验与持久化。

对外接口：
- ``DEFAULT_CONFIG``：全部已知配置项及其默认值。
- ``validate_config(cfg)``：校验并规范化配置，返回包含全部已知键的新 dict；
  缺省键补默认值，未知键忽略，不修改传入对象。非法值抛中文 ``ValueError``。
- ``load_config(path=None)``：读取配置，默认 ``ROOT/gui_config.json``。
- ``save_config(cfg, path=None)``：校验后以 UTF-8 JSON 原子写入，返回目标 ``Path``。

容错策略（load_config）：
1. 文件不存在、无法读取/解码、JSON 损坏或顶层不是 JSON 对象（dict）时，
   整体回退为 ``DEFAULT_CONFIG`` 的独立副本，不抛异常。
2. 顶层是 dict 时按字段合并：合法字段保留并规范化，缺失字段补默认值，
   未知字段忽略；某个字段非法时只把该字段回退到默认值，其他合法字段保留。
3. ``delay_min``/``delay_max`` 除各自校验外还有联合约束
   ``0 <= delay_min <= delay_max``。若合并后联合约束不成立，则这两个字段
   成对回退为默认值（0.8 / 2.5），其他字段仍保留。

数值规范：
- 整数字段：time_ms、threads、strength、max_moves；接受 int、整数值 float
  和数字字符串（如 "1500"、"1500.0"），拒绝 bool。
- 浮点字段：delay_min、delay_max、cf_wait；接受数字和数字字符串，统一转 float，
  拒绝 bool、NaN 与无穷大。
- delay_seed：接受整数（含数字字符串、整数值 float）、None；空白字符串按 None
  处理，表示不固定随机种子。
- single_difficulty：单人模式难度，允许 easy/medium/hard/extreme，默认 extreme；
  去首尾空白并转小写后校验。
- single_side：单人模式先后手，允许 black/white，默认 black；
  去首尾空白并转小写后校验。

P0 连续对局 / 账号配置（追加在原 14 个键之后，原键顺序不变，共 18 键）：
- games：连续对局总局数，整数，默认 1，要求 >= 1（接受整数值字符串/浮点，拒绝 bool）。
- auto_rematch：一局结束后是否自动再来一局，布尔，默认 True。接受 bool、0/1、
  "true"/"false"/"1"/"0"/"yes"/"no"/"on"/"off"/"是"/"否" 等（忽略空白与大小写）。
- stop_on_loss：输一局就停止连续对局，布尔，默认 False，接受规则同上。
- profile：账号配置名（对应 profiles/<name> 这个 Chrome 用户数据目录），
  字符串，默认 "browser_single"；去首尾空白后必须非空，只允许英文字母、数字、
  下划线和连字符，长度 1~40。

P1 仅提示 / 延迟策略 / 窗口体验（追加在原 18 个键之后，共 25 键，原键顺序不变）：
- hint_only：仅提示（不落子）模式，布尔，默认 False。为 True 时 BotController 以
  dry_run 运行：只计算并高亮建议落点，由用户在 Chrome 里自己落子。
- delay_dist：每手延迟分布，字符串，默认 "uniform"；允许 uniform / fixed /
  normal / lognormal（去首尾空白并转小写后校验，取值来自 delay_policy.DISTRIBUTIONS）。
- long_think_prob：触发「长考」的概率，浮点，默认 0.0，要求 0 <= p <= 1；
  拒绝 bool、NaN、无穷大。
- long_think_extra：长考时额外增加的秒数，浮点，默认 0.0，要求 >= 0。
- delay_schedule：按手指定的延迟序列（秒），字符串，默认 ""；空白等价于不用序列；
  非空时必须是逗号分隔的有限非负数（如 "2, 1.5, 1"），用
  delay_policy.parse_schedule 校验，非法抛中文 ValueError；序列非空时优先于分布。
- always_on_top：窗口置顶，布尔，默认 False。
- sound_on：对局结束 / 出现建议落点时播放系统提示音，布尔，默认 False。
"""

from __future__ import annotations

import json
import logging
import math
import os
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .delay_policy import DISTRIBUTIONS as DELAY_DISTRIBUTIONS, parse_schedule
from .profiles import DEFAULT_PROFILE, MAX_PROFILE_NAME_LEN, is_valid_profile_name

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = ROOT / "gui_config.json"

# 键的顺序同时也是 validate_config 输出与 JSON 落盘的顺序。
DEFAULT_CONFIG: dict[str, Any] = {
    "mode": "浏览器·公开匹配（游客）",
    "name": "MyBot",
    "opponent_name": "Dummy",
    "time_ms": 1500,
    "threads": 2,
    "strength": 100,
    "delay_min": 0.8,
    "delay_max": 2.5,
    "delay_seed": 42,
    "max_moves": 100,
    "cf_wait": 45,
    "invite": "",
    "single_difficulty": "extreme",
    "single_side": "black",
    # ---- P0：连续对局 / 战绩 / 账号配置（追加在末尾，保持原 14 键顺序不变） ----
    "games": 1,
    "auto_rematch": True,
    "stop_on_loss": False,
    "profile": DEFAULT_PROFILE,
    # ---- P1：仅提示 / 延迟策略 / 窗口体验（追加在末尾，保持原 18 键顺序不变） ----
    "hint_only": False,
    "delay_dist": "uniform",
    "long_think_prob": 0.0,
    "long_think_extra": 0.0,
    "delay_schedule": "",
    "always_on_top": False,
    "sound_on": False,
}

SINGLE_DIFFICULTIES = ("easy", "medium", "hard", "extreme")
SINGLE_SIDES = ("black", "white")

_INT_FIELDS = ("time_ms", "threads", "strength", "max_moves", "games")
_FLOAT_FIELDS = ("delay_min", "delay_max", "cf_wait", "long_think_prob", "long_think_extra")
_BOOL_FIELDS = ("auto_rematch", "stop_on_loss", "hint_only", "always_on_top", "sound_on")
_TEXT_FIELDS = (
    "mode",
    "name",
    "opponent_name",
    "invite",
    "single_difficulty",
    "single_side",
    "profile",
    "delay_dist",
    "delay_schedule",
)

# 布尔字段接受的文本写法（去首尾空白、转小写后比较）。
_TRUE_WORDS = frozenset({"true", "1", "yes", "y", "t", "on", "是", "开", "启用"})
_FALSE_WORDS = frozenset({"false", "0", "no", "n", "f", "off", "否", "关", "关闭", "禁用"})

__all__ = [
    "ROOT",
    "DEFAULT_CONFIG_PATH",
    "DEFAULT_CONFIG",
    "SINGLE_DIFFICULTIES",
    "SINGLE_SIDES",
    "DELAY_DISTRIBUTIONS",
    "validate_config",
    "load_config",
    "save_config",
]


# --------------------------------------------------------------------------- #
# 基础类型转换
# --------------------------------------------------------------------------- #
def _to_int(value: Any, label: str) -> int:
    """把 value 转成 int；失败抛带字段名的中文 ValueError。"""
    if isinstance(value, bool):
        raise ValueError(f"{label}必须是整数")
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if math.isfinite(value) and value.is_integer():
            return int(value)
        raise ValueError(f"{label}必须是整数")
    if isinstance(value, str):
        text = value.strip()
        if not text:
            raise ValueError(f"{label}必须是整数")
        try:
            return int(text)
        except ValueError:
            # 兼容 "1500.0"、"1e3" 这类整数值的字符串写法。
            try:
                number = float(text)
            except (ValueError, OverflowError):
                raise ValueError(f"{label}必须是整数") from None
            if math.isfinite(number) and number.is_integer():
                return int(number)
            raise ValueError(f"{label}必须是整数") from None
    raise ValueError(f"{label}必须是整数")


def _to_float(value: Any, label: str) -> float:
    """把 value 转成有限 float；失败抛带字段名的中文 ValueError。"""
    if isinstance(value, bool):
        raise ValueError(f"{label}必须是数字")
    if isinstance(value, (int, float)):
        try:
            number = float(value)
        except OverflowError:
            raise ValueError(f"{label}超出可表示范围") from None
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            raise ValueError(f"{label}必须是数字")
        try:
            number = float(text)
        except (ValueError, OverflowError):
            raise ValueError(f"{label}必须是数字") from None
    else:
        raise ValueError(f"{label}必须是数字")
    if not math.isfinite(number):
        raise ValueError(f"{label}必须是有限数字")
    # 避免把 -0.0 写进 JSON。
    return 0.0 if number == 0 else number


def _to_text(value: Any, label: str) -> str:
    """要求字符串并去除首尾空白；非字符串抛中文 ValueError。"""
    if not isinstance(value, str):
        raise ValueError(f"{label}必须是字符串")
    return value.strip()


def _to_seed(value: Any) -> int | None:
    """随机种子：int 或 None；数字字符串按整数解析，空白字符串视为 None。"""
    if value is None:
        return None
    if isinstance(value, str) and not value.strip():
        return None
    return _to_int(value, "随机种子 delay_seed ")


def _to_bool(value: Any, label: str) -> bool:
    """把 value 规范化为 bool；失败抛带字段名的中文 ValueError。

    接受：bool；int 0/1；文本 "true"/"false"/"1"/"0"/"yes"/"no"/"on"/"off"/
    "y"/"n"/"t"/"f"/"是"/"否"/"开"/"关"/"启用"/"禁用"/"关闭"（忽略空白与大小写）。
    其余一律拒绝（包括 int 2、float 1.0、None、空串、列表、字典）。
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        if value == 1:
            return True
        if value == 0:
            return False
        raise ValueError(f"{label}必须是布尔值（true/false 或 1/0）")
    if isinstance(value, str):
        text = value.strip().lower()
        if text in _TRUE_WORDS:
            return True
        if text in _FALSE_WORDS:
            return False
        raise ValueError(f"{label}必须是布尔值（true/false 或 1/0）")
    raise ValueError(f"{label}必须是布尔值（true/false 或 1/0）")


# --------------------------------------------------------------------------- #
# 单字段规范化
# --------------------------------------------------------------------------- #
def _normalize_field(key: str, value: Any) -> Any:
    """校验并规范化单个已知字段，失败抛中文 ValueError。"""
    if key == "mode":
        text = _to_text(value, "模式 mode ")
        if not text:
            raise ValueError("模式 mode 不能为空")
        return text
    if key == "name":
        text = _to_text(value, "昵称 name ")
        if not text:
            raise ValueError("昵称 name 不能为空")
        return text
    if key == "opponent_name":
        # 对手昵称允许留空（GUI 可按需使用默认对手名）。
        return _to_text(value, "对手昵称 opponent_name ")
    if key == "invite":
        return _to_text(value, "邀请链接 invite ")
    if key == "single_difficulty":
        text = _to_text(value, "单人模式难度 single_difficulty ").lower()
        if text not in SINGLE_DIFFICULTIES:
            raise ValueError(
                "单人模式难度 single_difficulty 必须是 "
                "easy、medium、hard、extreme 之一"
            )
        return text
    if key == "single_side":
        text = _to_text(value, "单人模式先后手 single_side ").lower()
        if text not in SINGLE_SIDES:
            raise ValueError(
                "单人模式先后手 single_side 必须是 black 或 white"
            )
        return text
    if key == "profile":
        if not isinstance(value, str):
            raise ValueError("账号配置 profile 必须是字符串")
        text = value.strip()
        if not text:
            raise ValueError("账号配置 profile 不能为空")
        if not is_valid_profile_name(text):
            raise ValueError(
                "账号配置 profile 不合法：只能包含英文字母、数字、下划线和连字符，"
                f"长度 1 到 {MAX_PROFILE_NAME_LEN} 个字符，且不能包含路径分隔符、.. 或 Windows 保留名"
            )
        return text
    if key == "auto_rematch":
        return _to_bool(value, "自动再来一局 auto_rematch ")
    if key == "stop_on_loss":
        return _to_bool(value, "输一局就停 stop_on_loss ")
    if key == "games":
        number = _to_int(value, "连续局数 games ")
        if number < 1:
            raise ValueError("连续局数 games 必须大于等于 1")
        return number
    if key == "delay_dist":
        text = _to_text(value, "延迟分布 delay_dist ").lower()
        if text not in DELAY_DISTRIBUTIONS:
            raise ValueError(
                "延迟分布 delay_dist 必须是 " + "、".join(DELAY_DISTRIBUTIONS) + " 之一"
            )
        return text
    if key == "long_think_prob":
        number = _to_float(value, "长考概率 long_think_prob ")
        if not 0.0 <= number <= 1.0:
            raise ValueError("长考概率 long_think_prob 必须在 0 到 1 之间")
        return number
    if key == "long_think_extra":
        number = _to_float(value, "长考加时 long_think_extra ")
        if number < 0:
            raise ValueError("长考加时 long_think_extra 不能小于 0 秒")
        return number
    if key == "delay_schedule":
        if not isinstance(value, str):
            raise ValueError("延迟序列 delay_schedule 必须是字符串（逗号分隔的非负数，如 2, 1.5, 1）")
        text = value.strip()
        if text:
            try:
                parse_schedule(text)
            except ValueError as exc:
                raise ValueError(f"延迟序列 delay_schedule 不合法：{exc}") from None
        return text
    if key == "hint_only":
        return _to_bool(value, "仅提示 hint_only ")
    if key == "always_on_top":
        return _to_bool(value, "窗口置顶 always_on_top ")
    if key == "sound_on":
        return _to_bool(value, "提示音 sound_on ")
    if key == "delay_seed":
        return _to_seed(value)
    if key == "time_ms":
        number = _to_int(value, "思考时间 time_ms ")
        if number < 50:
            raise ValueError("思考时间 time_ms 不能小于 50 毫秒")
        return number
    if key == "threads":
        number = _to_int(value, "线程数 threads ")
        if number < 1:
            raise ValueError("线程数 threads 必须大于等于 1")
        return number
    if key == "strength":
        number = _to_int(value, "强度 strength ")
        if not 0 <= number <= 100:
            raise ValueError("强度 strength 必须在 0 到 100 之间")
        return number
    if key == "delay_min":
        number = _to_float(value, "延迟最小 delay_min ")
        if number < 0:
            raise ValueError("延迟最小 delay_min 不能小于 0 秒")
        return number
    if key == "delay_max":
        number = _to_float(value, "延迟最大 delay_max ")
        if number < 0:
            raise ValueError("延迟最大 delay_max 不能小于 0 秒")
        return number
    if key == "max_moves":
        number = _to_int(value, "最多手数 max_moves ")
        if number < 1:
            raise ValueError("最多手数 max_moves 必须大于等于 1")
        return number
    if key == "cf_wait":
        number = _to_float(value, "CF 等待时间 cf_wait ")
        if number < 0:
            raise ValueError("CF 等待时间 cf_wait 不能小于 0 秒")
        return number
    # 正常情况下不会到这里；保留防御性分支，避免未来新增键静默漏校验。
    raise ValueError(f"未知配置项：{key}")


# --------------------------------------------------------------------------- #
# 公共接口
# --------------------------------------------------------------------------- #
def validate_config(cfg: Mapping[str, Any]) -> dict[str, Any]:
    """校验并规范化配置，返回包含全部已知键的新 dict。

    - 缺少的已知键使用 ``DEFAULT_CONFIG`` 中的默认值补齐；
    - 未知键被忽略；返回 dict 只包含 ``DEFAULT_CONFIG`` 的键；
    - 数值字段接受数字字符串并转换类型（整数 → int，延迟/等待秒数 → float）；
    - 非法值抛 ``ValueError``，消息为中文并带字段名；
    - 不修改传入的 ``cfg``。

    校验规则：
    mode 非空字符串；name 非空字符串；opponent_name/invite 字符串；
    time_ms >= 50；threads >= 1；0 <= strength <= 100；
    0 <= delay_min <= delay_max；max_moves >= 1；cf_wait >= 0；
    delay_seed 为整数或 None（空白字符串按 None 处理）；
    single_difficulty 为 easy/medium/hard/extreme 之一（忽略首尾空白与大小写）；
    single_side 为 black/white 之一（忽略首尾空白与大小写）；
    games 为 >= 1 的整数；
    auto_rematch / stop_on_loss 为布尔（接受 bool、0/1、true/false 等写法）；
    profile 为去空白后非空、只含字母数字下划线连字符且长度 1~40 的字符串。
    hint_only / always_on_top / sound_on 为布尔（接受规则同 auto_rematch）；
    delay_dist 为 uniform/fixed/normal/lognormal 之一（忽略首尾空白与大小写）；
    long_think_prob 为 0~1 的有限数字（转 float）；long_think_extra 为 >= 0 的有限数字（转 float）；
    delay_schedule 为空白或逗号分隔的有限非负数（经 delay_policy.parse_schedule 校验，去首尾空白）。
    """
    if not isinstance(cfg, Mapping):
        raise ValueError("配置必须是字典（dict）")

    normalized: dict[str, Any] = {}
    for key, default in DEFAULT_CONFIG.items():
        raw = cfg[key] if key in cfg else default
        normalized[key] = _normalize_field(key, raw)

    if normalized["delay_min"] > normalized["delay_max"]:
        raise ValueError(
            "延迟范围无效：要求 0 <= delay_min <= delay_max"
            f"（当前 delay_min={normalized['delay_min']}, "
            f"delay_max={normalized['delay_max']}）"
        )
    return normalized


def _resolve_path(path: str | os.PathLike[str] | None) -> Path:
    """显式路径原样转 Path；未指定时使用 ROOT/gui_config.json。"""
    return Path(path) if path is not None else DEFAULT_CONFIG_PATH


def load_config(path: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """读取 GUI 配置，默认路径为 ``ROOT/gui_config.json``。

    返回的始终是包含全部已知键的规范化 dict，且为独立副本，调用方可以随意修改。

    容错策略：
    - 文件不存在：静默返回默认配置副本（只记 debug 日志）。
    - 读取失败（OSError/UnicodeError）、JSON 损坏、顶层不是 dict：
      记录 warning 并整体回退为默认配置副本，不抛异常。
    - 顶层是 dict：与默认值合并，未知键忽略；逐字段校验，某个字段非法时
      只把该字段回退为默认值并记 warning，其他合法字段保留。若
      delay_min/delay_max 联合约束不成立，则这两个字段成对回退默认值。
       single_difficulty/single_side 非法时同样只单独回退默认值
       （extreme/black），不影响其他字段。games/auto_rematch/stop_on_loss/profile
       非法时也只单独回退各自的默认值（1/True/False/"browser_single"），
       旧版本（14 键或更早）的配置文件读取后自动补齐这 4 个新键。
       P1 的 7 个键（hint_only/delay_dist/long_think_prob/long_think_extra/
       delay_schedule/always_on_top/sound_on）同样逐项校验、非法时只回退该字段
       默认值（False/"uniform"/0.0/0.0/""/False/False）；旧版 18 键配置读取后
       自动补齐这 7 个新键。
    """
    target = _resolve_path(path)
    try:
        text = target.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        logger.debug("配置文件不存在，使用默认配置：%s", target)
        return dict(DEFAULT_CONFIG)
    except (OSError, UnicodeError) as exc:
        logger.warning("读取配置文件 %s 失败，使用默认配置：%s", target, exc)
        return dict(DEFAULT_CONFIG)

    try:
        raw = json.loads(text)
    except (json.JSONDecodeError, ValueError, RecursionError) as exc:
        logger.warning("配置文件 %s 不是合法 JSON，使用默认配置：%s", target, exc)
        return dict(DEFAULT_CONFIG)

    if not isinstance(raw, dict):
        logger.warning(
            "配置文件 %s 顶层不是 JSON 对象（实际为 %s），使用默认配置",
            target,
            type(raw).__name__,
        )
        return dict(DEFAULT_CONFIG)

    # 逐字段容错合并：非法字段单独回退默认，保留其余合法字段。
    merged: dict[str, Any] = dict(DEFAULT_CONFIG)
    for key, default in DEFAULT_CONFIG.items():
        if key not in raw:
            continue
        try:
            merged[key] = _normalize_field(key, raw[key])
        except ValueError as exc:
            logger.warning(
                "配置字段 %s 的值无效，回退默认值 %r：%s",
                key,
                default,
                exc,
            )

    # 延迟范围是联合约束；任一端非法已单独回退，这里处理两端各自合法但
    # min > max（或仅给了一端导致与默认另一端冲突）的情况。
    if merged["delay_min"] > merged["delay_max"]:
        logger.warning(
            "配置延迟范围无效（delay_min=%r, delay_max=%r），两项回退默认值 %r / %r",
            merged["delay_min"],
            merged["delay_max"],
            DEFAULT_CONFIG["delay_min"],
            DEFAULT_CONFIG["delay_max"],
        )
        merged["delay_min"] = DEFAULT_CONFIG["delay_min"]
        merged["delay_max"] = DEFAULT_CONFIG["delay_max"]

    # 理论上上面已经得到合法完整配置；再跑一遍公共校验作为最后防线。
    try:
        return validate_config(merged)
    except ValueError as exc:  # pragma: no cover - 防御性兜底
        logger.warning("配置合并后仍未通过校验，整体回退默认配置：%s", exc)
        return dict(DEFAULT_CONFIG)


def save_config(
    cfg: Mapping[str, Any],
    path: str | os.PathLike[str] | None = None,
) -> Path:
    """校验配置并以 UTF-8 JSON 原子写入，返回目标 ``Path``。

    - 先调用 ``validate_config``；非法配置直接抛 ``ValueError``，不创建目录、
      不触碰目标文件。
    - 默认写入 ``ROOT/gui_config.json``；显式路径支持 str 或 Path。
    - 只写入规范化后的已知键（未知键被丢弃），编码 UTF-8，
      ``ensure_ascii=False, indent=2``，中文不转义。
    - 在目标同目录创建临时文件，写完 flush + fsync 后用 ``os.replace`` 原子替换；
      任一步失败会清理临时文件并抛出原异常，已有目标文件保持原样。
    """
    normalized = validate_config(cfg)
    target = _resolve_path(path)
    target.parent.mkdir(parents=True, exist_ok=True)

    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target.name}.",
        suffix=".tmp",
        dir=str(target.parent),
    )
    fd_open = True
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            fd_open = False
            json.dump(normalized, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, target)
    except BaseException:
        if fd_open:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return target
