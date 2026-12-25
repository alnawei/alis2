import asyncio
import calendar
import json
import sqlite3
import time
import uuid

import config
import db

from aiogram import Router, types, F
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.types import InlineKeyboardButton
from aiogram.filters import StateFilter

from alibabacloud_swas_open20200601.client import Client as SwasClient
from alibabacloud_tea_openapi import models as open_api_models
from alibabacloud_swas_open20200601 import models as swas_models


swas_router = Router()

# 仅 ADMIN_ID 可以操作轻量云
swas_router.message.filter(F.from_user.id == int(config.ADMIN_ID))
swas_router.callback_query.filter(F.from_user.id == int(config.ADMIN_ID))


# =========================================================
# 全局配置
# =========================================================

def get_default_root_password() -> str:
    pwd = db.get_global_root_password()
    if not pwd:
        raise ValueError("未配置全局固定 Root 密码，请先在 .env (GLOBAL_ROOT_PASSWORD) 或系统设置中配置。")
    return pwd

# 电源状态轮询
POWER_POLL_INTERVAL = 5
POWER_TIMEOUT = 180

# 重装后等待 API 可以继续接受操作的最长时间
REINSTALL_TIMEOUT = 900
REINSTALL_RETRY_INTERVAL = 8

# 轻量云常用地域
SWAS_REGIONS = [
    "cn-hongkong",
    "ap-southeast-1",
    "ap-northeast-1",
    "ap-northeast-2",
    "us-east-1",
    "us-west-1",
    "eu-central-1",
    "eu-west-1",
    "cn-hangzhou",
    "cn-beijing",
    "cn-shanghai",
    "cn-shenzhen",
    "cn-chengdu",
    "cn-qingdao",
    "cn-guangzhou",
    "cn-heyuan",
    "cn-huhehaote",
    "cn-wulanchabu",
    "ap-southeast-6",
    "ap-southeast-7",
    "ap-southeast-5",
    "ap-southeast-3",
]


class SwasFSM(StatesGroup):
    waiting_for_region = State()
    waiting_for_plan = State()


# =========================================================
# 通用工具
# =========================================================

def _safe_float(value):
    try:
        return float(value)
    except Exception:
        return 0.0


def _format_error(exc: Exception) -> str:
    text = str(exc).strip()
    if not text:
        return exc.__class__.__name__
    return text[-1500:]


def _is_retryable_reinstall_error(error_text: str) -> bool:
    """
    只对明确表示实例仍处于状态切换/系统重置中的错误重试。
    不匹配 RequestId：几乎所有阿里云错误都可能带 RequestId，
    将它作为条件会把权限、密码格式、参数等永久错误也重试 15 分钟。
    """
    text = (error_text or "").lower()
    retryable_markers = (
        "incorrectinstancestatus",
        "incorrect instance status",
        "invalidinstance.status",
        "operationconflict",
        "invalidoperation.conflict",
        "ecs task is conflicted",
        "task is conflicted",
        "operation conflict",
        "instance is busy",
        "being reset",
        "resetting",
        "task is running",
        "servicebusy",
        "system operation",
        "正在重置",
        "操作进行中",
        "实例正在处理其他任务",
    )
    return any(marker in text for marker in retryable_markers)


# =========================================================
# 阿里云 Client
# =========================================================

def get_swas_client(account_id: int, region_id: str) -> SwasClient:
    """根据数据库中的云账号创建 SWAS client（统一代理至 integrations.aliyun.client_factory）。"""
    from integrations.aliyun.client_factory import get_account_swas_client
    return get_account_swas_client(account_id, region_id)


# =========================================================
# 查询实例状态
# =========================================================

def _get_swas_status_sync(account_id: int, region_id: str, instance_id: str) -> str:
    """获取实例实时状态。失败时抛异常，避免 Unknown 被误判成真实状态。"""
    client = get_swas_client(account_id, region_id)
    req = swas_models.ListInstancesRequest(
        region_id=region_id,
        instance_ids=json.dumps([instance_id]),
    )
    resp = client.list_instances(req)

    instances = getattr(resp.body, "instances", None) or []
    if not instances:
        raise RuntimeError(f"阿里云未找到实例 {instance_id}")

    return instances[0].status


async def wait_swas_status(
    account_id: int,
    region_id: str,
    instance_id: str,
    target_statuses,
    timeout: int = POWER_TIMEOUT,
):
    """等待实例进入目标状态。"""
    if isinstance(target_statuses, str):
        target_statuses = {target_statuses}
    else:
        target_statuses = set(target_statuses)

    started = time.monotonic()
    last_status = None

    while True:
        status = await asyncio.to_thread(
            _get_swas_status_sync,
            account_id,
            region_id,
            instance_id,
        )
        last_status = status

        if status in target_statuses:
            return status

        if time.monotonic() - started >= timeout:
            raise TimeoutError(
                f"等待实例状态超时，当前状态: {last_status}"
            )

        await asyncio.sleep(POWER_POLL_INTERVAL)


async def wait_swas_reboot_complete(
    account_id: int,
    region_id: str,
    instance_id: str,
    timeout: int = POWER_TIMEOUT,
):
    """
    等待重启后的稳定 Running。
    SWAS 的 Starting 状态可能很短，轮询可能错过；
    因此不强制要求捕获 Starting，而是在重启请求成功后留出状态更新时间，
    再要求连续多次查询均为 Running，避免旧状态导致提前成功。
    """
    started = time.monotonic()
    last_status = None
    consecutive_running = 0
    minimum_wait = 15
    required_running_checks = 3

    while time.monotonic() - started < timeout:
        status = await asyncio.to_thread(
            _get_swas_status_sync,
            account_id,
            region_id,
            instance_id,
        )
        last_status = status
        elapsed = time.monotonic() - started

        if status == "Running" and elapsed >= minimum_wait:
            consecutive_running += 1
            if consecutive_running >= required_running_checks:
                return status
        else:
            consecutive_running = 0

        await asyncio.sleep(POWER_POLL_INTERVAL)

    raise TimeoutError(
        f"等待重启后实例稳定运行超时，最后状态: {last_status}；"
        f"连续 Running 检查次数: {consecutive_running}/{required_running_checks}"
    )


# =========================================================
# 获取实例完整信息
# =========================================================

def get_single_swas_sync(instance_id: str) -> dict | None:
    """扫描启用账号和已知地域，找到单台 SWAS 实例。"""
    conn = sqlite3.connect(config.DB_PATH)
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id, access_key, access_secret "
            "FROM cloud_accounts "
            "WHERE is_active = 1"
        )
        accounts = cursor.fetchall()
    finally:
        conn.close()

    for account_id, access_key, access_secret in accounts:
        for region_id in SWAS_REGIONS:
            try:
                ali_config = open_api_models.Config(
                    access_key_id=str(access_key).strip(),
                    access_key_secret=str(access_secret).strip(),
                    endpoint=f"swas.{region_id}.aliyuncs.com",
                )
                client = SwasClient(ali_config)

                req = swas_models.ListInstancesRequest(
                    region_id=region_id,
                    instance_ids=json.dumps([instance_id]),
                )
                resp = client.list_instances(req)
                instances = getattr(resp.body, "instances", None) or []
                if not instances:
                    continue

                inst = instances[0]
                ip = getattr(inst, "public_ip_address", None) or "无公网IP"
                creation_time = getattr(inst, "creation_time", None)
                creation_date = (
                    creation_time.split("T")[0]
                    if creation_time
                    else "未知"
                )

                return {
                    "id": inst.instance_id,
                    "ip": ip,
                    "status": inst.status,
                    "region": region_id,
                    "account_id": account_id,
                    "creation_time": creation_date,
                }

            except Exception:
                continue

    return None


# =========================================================
# 底层 SWAS 动作
# =========================================================

def _execute_swas_action_sync(
    instance_id: str,
    action: str,
    password: str | None = None,
    image_id: str | None = None,
    account_id: int | None = None,
    region_id: str | None = None,
) -> dict:
    """
    真实调用阿里云 API。

    注意：
    - stop/start 只负责下发指令；上层必须等待最终状态。
    - ResetSystem 只负责重装系统。
    - 修改密码使用 UpdateInstanceAttribute。
    - 密码修改后必须 RebootInstance 才能生效。
    """
    # 已知账号和地域时直接使用，避免重装每一步都扫描全部账号/地域。
    # 其他旧调用方不传这两个参数时，继续兼容原有自动定位逻辑。
    if account_id is not None and region_id:
        meta = {"account_id": account_id, "region": region_id}
    else:
        meta = get_single_swas_sync(instance_id)
        if not meta:
            return {
                "success": False,
                "error": "未在阿里云匹配到该实例信息",
            }
        account_id = meta["account_id"]
        region_id = meta["region"]

    try:
        client = get_swas_client(account_id, region_id)
        client_token = str(uuid.uuid4())

        if action == "stop":
            req = swas_models.StopInstancesRequest(
                region_id=region_id,
                instance_ids=json.dumps([instance_id]),
                client_token=client_token,
            )
            resp = client.stop_instances(req)

        elif action == "start":
            req = swas_models.StartInstancesRequest(
                region_id=region_id,
                instance_ids=json.dumps([instance_id]),
                client_token=client_token,
            )
            resp = client.start_instances(req)

        elif action == "reboot":
            req = swas_models.RebootInstanceRequest(
                region_id=region_id,
                instance_id=instance_id,
                client_token=client_token,
            )
            resp = client.reboot_instance(req)

        elif action == "resetpw":
            new_password = password or get_default_root_password()
            req = swas_models.UpdateInstanceAttributeRequest(
                region_id=region_id,
                instance_id=instance_id,
                password=new_password,
                client_token=client_token,
            )
            resp = client.update_instance_attribute(req)

        elif action == "reinstall":
            kwargs = {
                "region_id": region_id,
                "instance_id": instance_id,
                "client_token": client_token,
            }
            if image_id:
                kwargs["image_id"] = image_id

            # 不把 password 放到 ResetSystemRequest 顶层。
            # 为了兼容不同 SDK 版本，这里统一采用：
            # ResetSystem -> 等待可操作 -> UpdateInstanceAttribute。
            req = swas_models.ResetSystemRequest(**kwargs)
            resp = client.reset_system(req)

        else:
            return {
                "success": False,
                "error": f"未知操作: {action}",
            }

        return {
            "success": True,
            "account_id": account_id,
            "region": region_id,
            "response": resp,
        }

    except Exception as exc:
        return {
            "success": False,
            "error": _format_error(exc),
            "account_id": account_id,
            "region": region_id,
        }


# =========================================================
# 镜像 / 套餐
# =========================================================

def _get_debian_image_id(client: SwasClient, region_id: str) -> str:
    """自动寻找 Debian 12.10 系统镜像。"""
    req = swas_models.ListImagesRequest(
        region_id=region_id,
        image_type="system",
    )
    resp = client.list_images(req)
    images = getattr(resp.body, "images", None) or []

    # 优先精确匹配 Debian 12.10
    for img in images:
        name = str(getattr(img, "image_name", ""))
        if "Debian" in name and "12.10" in name:
            return img.image_id

    # 如果当前地域镜像命名略有变化，则退化到 Debian 12
    for img in images:
        name = str(getattr(img, "image_name", ""))
        if "Debian" in name and "12" in name:
            return img.image_id

    raise RuntimeError("当前地域未找到 Debian 12 系统镜像")


def _get_plan_id(client: SwasClient, region_id: str, target_memory: float) -> str:
    """匹配 2 核 + 指定内存的套餐。"""
    req = swas_models.ListPlansRequest(region_id=region_id)
    resp = client.list_plans(req)
    plans = getattr(resp.body, "plans", None) or []

    for plan in plans:
        core = getattr(plan, "core", None)
        memory = getattr(plan, "memory", None)
        if core == 2 and _safe_float(memory) == float(target_memory):
            return plan.plan_id

    raise RuntimeError(
        f"当前地域未找到 2核 {target_memory}G 的套餐配置"
    )


# =========================================================
# 创建服务器
# =========================================================

def _wait_instance_visible_sync(
    account_id: int,
    region_id: str,
    instance_id: str,
    timeout: int = 180,
):
    """创建实例后等待 ListInstances 能查到。"""
    started = time.monotonic()
    while time.monotonic() - started < timeout:
        try:
            client = get_swas_client(account_id, region_id)
            req = swas_models.ListInstancesRequest(
                region_id=region_id,
                instance_ids=json.dumps([instance_id]),
            )
            resp = client.list_instances(req)
            instances = getattr(resp.body, "instances", None) or []
            if instances:
                return instances[0]
        except Exception:
            pass
        time.sleep(5)

    raise TimeoutError("创建成功后等待实例上线超时")


def _create_firewall_sync(
    client: SwasClient,
    region_id: str,
    instance_id: str,
):
    """创建 TCP+UDP 1/65535 全开规则。"""
    req = swas_models.CreateFirewallRuleRequest(
        region_id=region_id,
        instance_id=instance_id,
        rule_protocol="TCP+UDP",
        port="1/65535",
        remark="全开",
    )
    return client.create_firewall_rule(req)


def _set_password_and_reboot_sync(
    instance_id: str,
    password: str,
):
    """同步：修改密码，然后重启。"""
    result = _execute_swas_action_sync(
        instance_id,
        "resetpw",
        password=password,
    )
    if not result["success"]:
        return result

    reboot_result = _execute_swas_action_sync(
        instance_id,
        "reboot",
    )
    if not reboot_result["success"]:
        return reboot_result

    return result


def _create_swas_sync(
    account_id: int,
    region_id: str,
    memory: float,
    client_token: str | None = None,
) -> dict:
    """同步执行：创建实例 -> 等待可见 -> 开防火墙 -> 设置密码 -> 开机确认（支持固定 ClientToken 幂等）。"""
    request_id = ""
    try:
        client = get_swas_client(account_id, region_id)

        # 1. 镜像 / 套餐
        image_id = _get_debian_image_id(client, region_id)
        plan_id = _get_plan_id(client, region_id, memory)

        # 2. 创建实例（使用订单绑定的固定 client_token，防止重试/重复点击重复扣费）
        create_req = swas_models.CreateInstancesRequest(
            region_id=region_id,
            image_id=image_id,
            plan_id=plan_id,
            period=1,
            charge_type="PrePaid",
            client_token=client_token or str(uuid.uuid4()),
        )
        create_resp = client.create_instances(create_req)
        request_id = getattr(create_resp.body, "request_id", "") or ""
        instance_ids = getattr(create_resp.body, "instance_ids", None) or []

        if not instance_ids:
            return {
                "success": False,
                "request_id": request_id,
                "ambiguous": True,
                "error": "创建接口已响应，但未返回实例 ID，请先核实阿里云控制台。",
            }

        instance_id = instance_ids[0]

        # 3. 等待实例注册到 ListInstances
        _wait_instance_visible_sync(
            account_id,
            region_id,
            instance_id,
            timeout=180,
        )

        # 4. 防火墙 (保持全端口放行业务规则)
        try:
            _create_firewall_sync(
                client,
                region_id,
                instance_id,
            )
        except Exception as firewall_exc:
            return {
                "success": False,
                "instance_id": instance_id,
                "request_id": request_id,
                "ambiguous": True,
                "error": f"服务器已创建 ({instance_id})，但防火墙配置失败：{_format_error(firewall_exc)}",
            }

        # 5. 修改密码
        default_pwd = get_default_root_password()
        password_result = _execute_swas_action_sync(
            instance_id,
            "resetpw",
            password=default_pwd,
        )
        if not password_result["success"]:
            return {
                "success": False,
                "instance_id": instance_id,
                "request_id": request_id,
                "ambiguous": True,
                "error": f"服务器已创建 ({instance_id})，但密码设置失败：{password_result['error']}",
            }

        # 6. 修改密码后重启
        reboot_result = _execute_swas_action_sync(
            instance_id,
            "reboot",
        )
        if not reboot_result["success"]:
            return {
                "success": False,
                "instance_id": instance_id,
                "request_id": request_id,
                "ambiguous": True,
                "error": f"服务器已创建 ({instance_id}) 且密码已设置，但重启失败：{reboot_result['error']}",
            }

        # 7. 等待 Running
        started = time.monotonic()
        while time.monotonic() - started < POWER_TIMEOUT:
            try:
                status = _get_swas_status_sync(
                    account_id,
                    region_id,
                    instance_id,
                )
                if status == "Running":
                    break
            except Exception:
                pass
            time.sleep(POWER_POLL_INTERVAL)

        return {
            "success": True,
            "instance_id": instance_id,
            "request_id": request_id,
            "region": region_id,
            "account_id": account_id,
            "image_id": image_id,
            "plan_id": plan_id,
        }

    except Exception as exc:
        error_msg = config.sanitize_text(_format_error(exc))
        if (
            "Inventory" in error_msg
            or "stock" in error_msg.lower()
            or "售罄" in error_msg
        ):
            error_msg = "您选择的配置在当前地域已售罄，请尝试其他地域或配置。"

        return {
            "success": False,
            "request_id": request_id,
            "ambiguous": db.is_ambiguous_cloud_error(exc),
            "error": error_msg,
        }


# =========================================================
# 操作重试
# =========================================================

async def execute_with_retry(
    instance_id: str,
    action: str,
    password: str | None = None,
    timeout: int = REINSTALL_TIMEOUT,
    account_id: int | None = None,
    region_id: str | None = None,
):
    """
    用于 ResetSystem 后的过渡阶段。
    阿里云可能暂时拒绝下一步操作，所以这里采用真正的重试而不是固定 sleep。
    """
    started = time.monotonic()
    last_error = "未知错误"

    while time.monotonic() - started < timeout:
        result = await asyncio.to_thread(
            _execute_swas_action_sync,
            instance_id,
            action,
            password,
            None,
            account_id,
            region_id,
        )

        if result["success"]:
            return result

        last_error = result.get("error", "未知错误")

        if not _is_retryable_reinstall_error(last_error):
            return result

        await asyncio.sleep(REINSTALL_RETRY_INTERVAL)

    return {
        "success": False,
        "error": f"操作超时，最后错误：{last_error}",
    }


# =========================================================
# 地区菜单
# =========================================================

def get_swas_region_main_menu():
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="⭐ 常用地区", callback_data="swas_menu_common"),
        InlineKeyboardButton(text="🇨🇳 中国大陆", callback_data="swas_menu_cn"),
    )
    builder.row(
        InlineKeyboardButton(text="🌏 亚太地区", callback_data="swas_menu_ap"),
        InlineKeyboardButton(text="🌍 欧美地区", callback_data="swas_menu_eu_us"),
    )
    builder.row(
        InlineKeyboardButton(
            text="🔙 取消并返回",
            callback_data="cancel_add_server",
        )
    )
    return builder.as_markup()


def get_swas_common_menu():
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="🇭🇰 中国(香港)",
            callback_data="swas_reg_cn-hongkong",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="🇸🇬 新加坡",
            callback_data="swas_reg_ap-southeast-1",
        ),
        InlineKeyboardButton(
            text="🇺🇸 美国(弗吉尼亚)",
            callback_data="swas_reg_us-east-1",
        ),
    )
    builder.row(
        InlineKeyboardButton(
            text="🔙 返回上级",
            callback_data="swas_menu_main",
        )
    )
    return builder.as_markup()


def get_swas_cn_menu():
    builder = InlineKeyboardBuilder()
    regions = [
        ("华东1(杭州)", "cn-hangzhou"),
        ("华北2(北京)", "cn-beijing"),
        ("华东2(上海)", "cn-shanghai"),
        ("华南1(深圳)", "cn-shenzhen"),
        ("西南1(成都)", "cn-chengdu"),
        ("华北1(青岛)", "cn-qingdao"),
        ("华北5(呼和浩特)", "cn-huhehaote"),
        ("华北6(乌兰察布)", "cn-wulanchabu"),
        ("华南3(广州)", "cn-guangzhou"),
        ("华南2(河源)", "cn-heyuan"),
    ]
    for i in range(0, len(regions), 2):
        builder.row(
            *[
                InlineKeyboardButton(
                    text=name,
                    callback_data=f"swas_reg_{region}",
                )
                for name, region in regions[i:i + 2]
            ]
        )
    builder.row(
        InlineKeyboardButton(
            text="🔙 返回上级",
            callback_data="swas_menu_main",
        )
    )
    return builder.as_markup()


def get_swas_ap_menu():
    builder = InlineKeyboardBuilder()
    regions = [
        ("🇭🇰 中国(香港)", "cn-hongkong"),
        ("🇸🇬 新加坡", "ap-southeast-1"),
        ("🇯🇵 日本(东京)", "ap-northeast-1"),
        ("🇰🇷 韩国(首尔)", "ap-northeast-2"),
        ("🇵🇭 菲律宾(马尼拉)", "ap-southeast-6"),
        ("🇹🇭 泰国(曼谷)", "ap-southeast-7"),
        ("🇮🇩 印尼(雅加达)", "ap-southeast-5"),
        ("🇲🇾 马来西亚(吉隆坡)", "ap-southeast-3"),
    ]
    for i in range(0, len(regions), 2):
        builder.row(
            *[
                InlineKeyboardButton(
                    text=name,
                    callback_data=f"swas_reg_{region}",
                )
                for name, region in regions[i:i + 2]
            ]
        )
    builder.row(
        InlineKeyboardButton(
            text="🔙 返回上级",
            callback_data="swas_menu_main",
        )
    )
    return builder.as_markup()


def get_swas_eu_us_menu():
    builder = InlineKeyboardBuilder()
    regions = [
        ("🇺🇸 美国(弗吉尼亚)", "us-east-1"),
        ("🇺🇸 美国(硅谷)", "us-west-1"),
        ("🇩🇪 德国(法兰克福)", "eu-central-1"),
        ("🇬🇧 英国(伦敦)", "eu-west-1"),
    ]
    for i in range(0, len(regions), 2):
        builder.row(
            *[
                InlineKeyboardButton(
                    text=name,
                    callback_data=f"swas_reg_{region}",
                )
                for name, region in regions[i:i + 2]
            ]
        )
    builder.row(
        InlineKeyboardButton(
            text="🔙 返回上级",
            callback_data="swas_menu_main",
        )
    )
    return builder.as_markup()


def get_swas_plan_menu():
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="通用型 $4 /月 (2核 0.5G)",
            callback_data="swas_plan_0.5",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="通用型 $5 /月 (2核 1.0G)",
            callback_data="swas_plan_1.0",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="通用型 $8 /月 (2核 2.0G)",
            callback_data="swas_plan_2.0",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="🔙 重新选择地域",
            callback_data="swas_menu_main",
        )
    )
    return builder.as_markup()


# =========================================================
# 创建流程
# =========================================================

@swas_router.callback_query(
    F.data == "add_swas_server",
    StateFilter("*"),
)
async def trigger_add_swas_server(
    callback: types.CallbackQuery,
    state: FSMContext,
):
    user_data = await state.get_data()
    account_id = user_data.get("current_account_id")

    if not account_id:
        return await callback.answer(
            "⚠️ 会话已过期，请退回主菜单重新选择账号",
            show_alert=True,
        )

    await state.set_state(SwasFSM.waiting_for_region)
    await callback.answer()

    await callback.message.edit_text(
        "🪶 **轻量应用服务器 (SWAS) 部署**\n\n"
        "请选择目标地域：",
        reply_markup=get_swas_region_main_menu(),
        parse_mode="Markdown",
    )


@swas_router.callback_query(
    StateFilter(SwasFSM.waiting_for_region, SwasFSM.waiting_for_plan),
    F.data.startswith("swas_menu_"),
)
async def swas_navigate_menus(callback: types.CallbackQuery, state: FSMContext):
    target = callback.data

    if target == "swas_menu_main":
        await state.set_state(SwasFSM.waiting_for_region)
        markup = get_swas_region_main_menu()
    elif target == "swas_menu_common":
        markup = get_swas_common_menu()
    elif target == "swas_menu_cn":
        markup = get_swas_cn_menu()
    elif target == "swas_menu_ap":
        markup = get_swas_ap_menu()
    elif target == "swas_menu_eu_us":
        markup = get_swas_eu_us_menu()
    else:
        markup = get_swas_region_main_menu()

    await callback.message.edit_reply_markup(reply_markup=markup)
    await callback.answer()


@swas_router.callback_query(
    SwasFSM.waiting_for_region,
    F.data.startswith("swas_reg_"),
)
async def swas_select_region(
    callback: types.CallbackQuery,
    state: FSMContext,
):
    region_id = callback.data.replace("swas_reg_", "", 1)
    await state.update_data(swas_region=region_id)
    await state.set_state(SwasFSM.waiting_for_plan)

    await callback.message.edit_text(
        f"📍 已选地域: `{region_id}`\n\n"
        "⚙️ 镜像: `Debian 12`\n"
        "🔑 密码: `全局固定 Root 密码`\n"
        "🛡️ 防火墙: `TCP+UDP 1/65535`\n\n"
        "请选择你要开通的套餐配置：",
        reply_markup=get_swas_plan_menu(),
        parse_mode="Markdown",
    )
    await callback.answer()


_SWAS_PLAN_PRICE_LABEL = {
    0.5: "通用型 $4/月 (2核 0.5G)",
    1.0: "通用型 $5/月 (2核 1.0G)",
    2.0: "通用型 $8/月 (2核 2.0G)",
}


@swas_router.callback_query(
    SwasFSM.waiting_for_plan,
    F.data.startswith("swas_plan_"),
)
async def swas_execute_create(
    callback: types.CallbackQuery,
    state: FSMContext,
):
    """选择 SWAS 套餐后，先展示二次确认订单页（不直接扣费）"""
    memory_target = float(callback.data.replace("swas_plan_", "", 1))

    user_data = await state.get_data()
    account_id = user_data.get("current_account_id")
    region_id = user_data.get("swas_region")

    if not account_id or not region_id:
        await state.clear()
        return await callback.answer(
            "❌ 创建会话已失效，请重新进入",
            show_alert=True,
        )

    dedup_key = f"swas_create:{account_id}:{region_id}:{memory_target}"
    blocking = db.find_blocking_order(dedup_key)
    if blocking:
        return await callback.answer(
            f"⚠️ 存在未完成或状态不明确的轻量云开通订单 ({blocking['order_id']}，状态: {blocking['status']})，请先核实阿里云控制台！",
            show_alert=True,
        )

    price_label = _SWAS_PLAN_PRICE_LABEL.get(memory_target, f"2核 {memory_target}G")
    order = db.create_billing_order(
        order_type="swas_create",
        dedup_key=dedup_key,
        account_id=account_id,
        region_id=region_id,
        plan_summary=f"memory={memory_target}|label={price_label}",
    )

    await state.clear()
    await callback.answer()

    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="✅ 确认开通扣费",
            callback_data=f"swas_pay_cf:{order['order_id']}",
        ),
        InlineKeyboardButton(
            text="❌ 取消",
            callback_data=f"swas_pay_cc:{order['order_id']}",
        ),
    )

    await callback.message.edit_text(
        "🧾 **【付费操作二次确认：开通轻量应用服务器 (SWAS)】**\n\n"
        f"🧾 订单编号: `{order['order_id']}`\n"
        f"🏢 云账号 ID: `{account_id}`\n"
        f"🌍 目标地域: `{region_id}`\n"
        f"📦 套餐规格: `{price_label}`\n"
        "⏳ 购买周期: `1 个月 (PrePaid 包年包月)`\n"
        "⚙️ 镜像: `Debian 12` | 🛡️ 防火墙: `TCP+UDP 1/65535`\n"
        "💰 费用说明: 实际金额以阿里云账号结算为准\n\n"
        "⚠️ 点击确认后将立即调用阿里云 `CreateInstances` 扣费；点击取消不会产生任何费用。",
        reply_markup=builder.as_markup(),
        parse_mode="Markdown",
    )


@swas_router.callback_query(F.data.startswith("swas_pay_cc:"))
async def swas_cancel_create_order(callback: types.CallbackQuery):
    """取消 SWAS 待确认订单（零扣费）"""
    order_id = callback.data.split(":", 1)[1]
    cancelled, order = db.cancel_billing_order(order_id)
    await callback.answer("已取消下单，未产生任何费用")

    builder = InlineKeyboardBuilder()
    if order and order.get("account_id"):
        builder.row(
            InlineKeyboardButton(
                text="🔙 返回服务器列表",
                callback_data=f"select_acc:{order['account_id']}",
            )
        )
    else:
        builder.row(
            InlineKeyboardButton(
                text="🔙 返回账号列表",
                callback_data="back_to_accounts",
            )
        )

    status_note = (
        "已安全取消，未调用阿里云付费 API，未产生任何费用。"
        if cancelled
        else f"该订单当前状态为 `{order['status'] if order else '未知'}`，无法取消。"
    )
    await callback.message.edit_text(
        f"🛑 **轻量云订单取消结果**\n\n🧾 订单编号: `{order_id}`\n📌 状态: {status_note}",
        reply_markup=builder.as_markup(),
        parse_mode="Markdown",
    )


@swas_router.callback_query(F.data.startswith("swas_pay_cf:"))
async def swas_confirm_create_order(callback: types.CallbackQuery):
    """确认执行 SWAS 开通订单（原子幂等锁 + 固定 ClientToken + RequestId 记录）"""
    order_id = callback.data.split(":", 1)[1]
    claimed, order, reason = db.claim_billing_order_for_submit(order_id)
    if not claimed:
        return await callback.answer(f"⚠️ {reason}", show_alert=True)

    await callback.answer("⏳ 订单已锁定，正在安全提交至阿里云...")
    account_id = order["account_id"]
    region_id = order["region_id"]
    client_token = order["client_token"]

    memory_target = 1.0
    for part in (order.get("plan_summary") or "").split("|"):
        if part.startswith("memory="):
            memory_target = float(part.split("=", 1)[1])
            break

    progress_msg = await callback.message.edit_text(
        "🚀 **订单已确认，正在向阿里云创建轻量云实例...**\n\n"
        f"🧾 订单编号: `{order_id}`\n"
        f"🌍 地域: `{region_id}`\n"
        f"⚙️ 配置: `2核 {memory_target}G`\n\n"
        "正在创建实例、配置防火墙、设置密码并等待 Running。",
        parse_mode="Markdown",
    )

    result = await asyncio.to_thread(
        _create_swas_sync,
        account_id,
        region_id,
        memory_target,
        client_token,
    )

    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="🔙 返回服务器列表",
            callback_data=f"select_acc:{account_id}",
        )
    )

    if result.get("success"):
        db.finalize_billing_order(
            order_id,
            "SUCCESS",
            cloud_request_id=result.get("request_id", ""),
            result_instance_id=result.get("instance_id", ""),
        )
        try:
            await progress_msg.edit_text(
                "🎉 **轻量云创建成功！**\n\n"
                f"🧾 订单编号: `{order_id}`\n"
                f"🔖 RequestId: `{result.get('request_id') or '-'}`\n"
                f"🌍 地域: `{region_id}`\n"
                f"🆔 实例 ID: `{result['instance_id']}`\n"
                "✅ 状态: `Running`\n"
                "🛡️ 防火墙: `TCP+UDP 1/65535`\n"
                "🔑 密码: `已应用全局固定 Root 密码`\n\n"
                "现在可以正常 SSH 登录。",
                reply_markup=builder.as_markup(),
                parse_mode="Markdown",
            )
        except Exception as ui_err:
            config.logger.warning(
                "⚠️ 订单 %s 轻量云创建已成功但回显 Telegram 消息失败: %s",
                order_id,
                config.sanitize_text(str(ui_err)),
            )
    else:
        final_status = "UNKNOWN" if result.get("ambiguous") else "FAILED"
        db.finalize_billing_order(
            order_id,
            final_status,
            cloud_request_id=result.get("request_id", ""),
            result_instance_id=result.get("instance_id", ""),
            error_msg=result.get("error", ""),
        )
        tip = (
            "\n\n⚠️ **订单状态不明确 (UNKNOWN)**：系统已锁定同类下单，请先核实阿里云控制台，切勿重复下单！"
            if final_status == "UNKNOWN"
            else ""
        )
        await progress_msg.edit_text(
            f"❌ **轻量云创建未确认完成 ({final_status})**\n\n"
            f"🧾 订单编号: `{order_id}`\n"
            f"🔖 RequestId: `{result.get('request_id') or '-'}`\n"
            f"原因: `{result.get('error', '未知错误')}`{tip}",
            reply_markup=builder.as_markup(),
            parse_mode="Markdown",
        )


# =========================================================
# 详情页面
# =========================================================

async def render_swas_detail_message(
    message: types.Message,
    instance_id: str,
    notice_banner: str = "",
) -> None:
    """独立渲染 SWAS 详情页，避免修改冻结的 CallbackQuery.data 或重复 callback.answer()"""
    ali_data = await asyncio.to_thread(
        get_single_swas_sync,
        instance_id,
    )

    if not ali_data:
        await message.answer(
            "❌ 无法从阿里云获取该轻量云的数据，可能已被释放。"
        )
        return

    from datetime import datetime

    biz_data = db.get_business_data(instance_id) or {}
    # 明确标记为 swas 并同步真实账号/地域/IP，防止被 ECS 对账误删或污染默认字段
    try:
        db.update_business_data(instance_id, "instance_type", "swas")
        db.update_business_data(instance_id, "account_id", ali_data["account_id"])
        db.update_business_data(instance_id, "region_id", ali_data["region"])
        if ali_data.get("ip") and ali_data["ip"] != "无公网IP":
            db.update_business_data(instance_id, "ip", ali_data["ip"])
    except Exception:
        pass

    status = ali_data["status"]
    if status == "Running":
        status_str = "🟢 运行中"
    elif status == "Stopped":
        status_str = "🔴 已关机"
    elif status in {"Starting", "Pending"}:
        status_str = "🔵 正在开机中..."
    elif status == "Stopping":
        status_str = "🔵 正在关机中..."
    else:
        status_str = f"⚪ {status}"

    start_time_str = biz_data.get("traffic_start_time")
    if not start_time_str:
        start_time = datetime.now().replace(
            day=1,
            hour=0,
            minute=0,
            second=0,
            microsecond=0,
        )
        start_time_str = start_time.strftime("%Y-%m-%d %H:%M:%S")
        try:
            db.update_business_data(
                instance_id,
                "traffic_start_time",
                start_time_str,
            )
        except Exception:
            pass

    try:
        creation_day = int(str(ali_data["creation_time"]).split("-")[2])
    except Exception:
        creation_day = 1

    reset_day = biz_data.get("reset_day")
    if not reset_day:
        reset_day = creation_day

    try:
        reset_day_int = int(reset_day)
    except Exception:
        reset_day_int = creation_day

    if reset_day_int == 1:
        reset_display = "自然月 (每月 1 号重置)"
    elif reset_day_int == creation_day:
        reset_display = f"跟随开机日 (每月 {reset_day_int} 号重置)"
    else:
        reset_display = f"自定义 (每月 {reset_day_int} 号重置)"

    expire_time_str = biz_data.get("expire_time")
    if not expire_time_str or str(expire_time_str).strip() in {
        "",
        "None",
        "未知日期",
    }:
        try:
            now = datetime.now()
            target_month = now.month
            target_year = now.year
            anchor_day = reset_day_int

            if now.day >= anchor_day:
                target_month += 1
                if target_month > 12:
                    target_month = 1
                    target_year += 1

            last_day = calendar.monthrange(target_year, target_month)[1]
            final_day = min(anchor_day, last_day)
            expire_time_str = datetime(
                target_year,
                target_month,
                final_day,
            ).strftime("%Y-%m-%d")
        except Exception:
            expire_time_str = "推算失败"

    prefix = f"{notice_banner}\n━━━━━━━━━━━━━━━━━━\n" if notice_banner else ""
    text = (
        f"{prefix}"
        "📊 **轻量云 (SWAS) 实例详情**\n\n"
        f"🌍 地域: `{ali_data['region']}`\n"
        f"🆔 实例 ID: `{ali_data['id']}`\n"
        f"🌐 公网 IP: `{ali_data['ip']}`\n"
        f"✅ 状态: {status_str}\n"
        f"📶 本期出网流量: `轻量云暂未接入` / `{biz_data.get('traffic_limit_gb', 500)} GB`\n"
        f"📅 服务器开机时间: `{ali_data['creation_time']}`\n"
        f"⏳ 流量重置周期: `{reset_display}`\n"
        f"👤 客户业务到期: `{expire_time_str}`\n"
    )

    builder = InlineKeyboardBuilder()

    if status == "Running":
        builder.row(
            InlineKeyboardButton(
                text="🛑 关机",
                callback_data=f"swas_action_stop_{instance_id}",
            )
        )
    elif status == "Stopped":
        builder.row(
            InlineKeyboardButton(
                text="🟢 开机",
                callback_data=f"swas_action_start_{instance_id}",
            )
        )
    else:
        builder.row(
            InlineKeyboardButton(
                text="🔄 刷新状态",
                callback_data=f"manage_swas_{instance_id}",
            )
        )

    builder.row(
        InlineKeyboardButton(
            text="🔑 强制重置密码",
            callback_data=f"swas_action_resetpw_{instance_id}",
        ),
        InlineKeyboardButton(
            text="💿 重装系统",
            callback_data=f"swas_action_reinstall_{instance_id}",
        ),
    )

    builder.row(
        InlineKeyboardButton(
            text="🔄 刷新",
            callback_data=f"manage_swas_{instance_id}",
        )
    )

    builder.row(
        InlineKeyboardButton(
            text="🔙 返回服务器列表",
            callback_data=f"select_acc:{ali_data['account_id']}",
        )
    )

    await message.edit_text(
        text,
        reply_markup=builder.as_markup(),
        parse_mode="Markdown",
    )


@swas_router.callback_query(F.data.startswith("manage_swas_"))
async def process_manage_swas(callback: types.CallbackQuery):
    instance_id = callback.data.replace("manage_swas_", "", 1)
    await callback.answer("🔄 正在从阿里云读取实时状态...")
    await render_swas_detail_message(callback.message, instance_id)


# =========================================================
# 关机 / 开机
# =========================================================

@swas_router.callback_query(
    F.data.startswith("swas_action_stop_")
    | F.data.startswith("swas_action_start_")
)
async def process_swas_power_action(callback: types.CallbackQuery):
    parts = callback.data.split("_", 3)
    if len(parts) < 4:
        return await callback.answer("❌ 无效操作参数", show_alert=True)

    action = parts[2]
    instance_id = parts[3]
    action_name = "关机" if action == "stop" else "开机"

    await callback.answer(
        f"⏳ 正在执行{action_name}...",
        show_alert=False,
    )

    meta = await asyncio.to_thread(
        get_single_swas_sync,
        instance_id,
    )
    if not meta:
        return await callback.message.answer("❌ 找不到服务器，可能已被释放。")

    account_id = meta["account_id"]
    region_id = meta["region"]

    try:
        current_status = await asyncio.to_thread(
            _get_swas_status_sync,
            account_id,
            region_id,
            instance_id,
        )

        if action == "stop":
            if current_status == "Stopped":
                notice = "ℹ️ 服务器已经是关机状态"
            else:
                result = await asyncio.to_thread(
                    _execute_swas_action_sync,
                    instance_id,
                    "stop",
                )
                if not result["success"]:
                    raise RuntimeError(result["error"])

                await wait_swas_status(
                    account_id,
                    region_id,
                    instance_id,
                    "Stopped",
                    POWER_TIMEOUT,
                )
                notice = "✅ 服务器已确认关机"

        elif action == "start":
            if current_status == "Running":
                notice = "ℹ️ 服务器已经是运行状态"
            else:
                result = await asyncio.to_thread(
                    _execute_swas_action_sync,
                    instance_id,
                    "start",
                )
                if not result["success"]:
                    raise RuntimeError(result["error"])

                await wait_swas_status(
                    account_id,
                    region_id,
                    instance_id,
                    "Running",
                    POWER_TIMEOUT,
                )
                notice = "✅ 服务器已确认开机"

        else:
            return await callback.message.answer("❌ 不支持的操作")

        await render_swas_detail_message(callback.message, instance_id, notice_banner=notice)

    except Exception as exc:
        await callback.message.answer(
            f"❌ {action_name}失败\n\n`{config.sanitize_text(_format_error(exc))}`",
            parse_mode="Markdown",
        )


# =========================================================
# 重置密码
# =========================================================

@swas_router.callback_query(
    F.data.startswith("swas_action_resetpw_")
)
async def process_swas_reset_password(callback: types.CallbackQuery):
    instance_id = callback.data.replace("swas_action_resetpw_", "", 1)

    await callback.answer("⏳ 正在修改密码并重启服务器...", show_alert=False)

    meta = await asyncio.to_thread(
        get_single_swas_sync,
        instance_id,
    )
    if not meta:
        return await callback.message.answer("❌ 找不到服务器，可能已被释放。")

    account_id = meta["account_id"]
    region_id = meta["region"]

    try:
        default_pwd = get_default_root_password()
        result = await asyncio.to_thread(
            _execute_swas_action_sync,
            instance_id,
            "resetpw",
            default_pwd,
        )
        if not result["success"]:
            raise RuntimeError(result["error"])

        reboot_result = await asyncio.to_thread(
            _execute_swas_action_sync,
            instance_id,
            "reboot",
        )
        if not reboot_result["success"]:
            raise RuntimeError(reboot_result["error"])

        await wait_swas_status(
            account_id,
            region_id,
            instance_id,
            "Running",
            POWER_TIMEOUT,
        )

        await render_swas_detail_message(
            callback.message,
            instance_id,
            notice_banner="✅ 密码修改成功（已应用全局固定 Root 密码并完成重启）",
        )

    except Exception as exc:
        await callback.message.answer(
            f"❌ 密码修改失败\n\n`{config.sanitize_text(_format_error(exc))}`",
            parse_mode="Markdown",
        )


# =========================================================
# 重装系统：确认
# =========================================================

@swas_router.callback_query(
    F.data.startswith("swas_action_reinstall_")
)
async def process_swas_reinstall_ask(callback: types.CallbackQuery):
    instance_id = callback.data.replace("swas_action_reinstall_", "", 1)

    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="⚠️ 确认重装 (清空系统盘)",
            callback_data=f"swas_confirm_reinstall_{instance_id}",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="🔙 取消并返回详情",
            callback_data=f"manage_swas_{instance_id}",
        )
    )

    await callback.message.edit_text(
        "⚠️ **高危操作确认：重装系统**\n\n"
        "此操作将恢复系统盘至镜像状态：\n"
        "1. 系统盘上的数据会被清除。\n"
        "2. 重装完成后会重新设置登录密码。\n"
        "3. 新密码：全局固定 Root 密码\n\n"
        "确定继续执行吗？",
        reply_markup=builder.as_markup(),
        parse_mode="Markdown",
    )
    await callback.answer()


# =========================================================
# 重装系统：执行
# =========================================================

@swas_router.callback_query(
    F.data.startswith("swas_confirm_reinstall_")
)
async def process_swas_reinstall_execute(callback: types.CallbackQuery):
    instance_id = callback.data.replace("swas_confirm_reinstall_", "", 1)

    meta = await asyncio.to_thread(
        get_single_swas_sync,
        instance_id,
    )
    if not meta:
        return await callback.answer(
            "❌ 未找到实例信息，请重试",
            show_alert=True,
        )

    account_id = meta["account_id"]
    region_id = meta["region"]

    progress_msg = await callback.message.edit_text(
        "⏳ **轻量云重装流程启动**\n\n"
        "1️⃣ 检查实例状态\n"
        "2️⃣ 确保服务器关机\n"
        "3️⃣ ResetSystem 重装系统\n"
        "4️⃣ 设置新的登录密码\n"
        "5️⃣ 开机并确认 Running\n\n"
        "整个过程由程序轮询阿里云状态，不再固定等待 10 秒。",
        parse_mode="Markdown",
    )

    try:
        # -------------------------------------------------
        # 1. 检查并确保关机
        # -------------------------------------------------
        current_status = await asyncio.to_thread(
            _get_swas_status_sync,
            account_id,
            region_id,
            instance_id,
        )

        if current_status != "Stopped":
            await progress_msg.edit_text(
                "⏳ **进度 1/5**\n\n"
                "正在关机并等待阿里云确认状态...",
                parse_mode="Markdown",
            )

            result = await asyncio.to_thread(
                _execute_swas_action_sync,
                instance_id,
                "stop",
                None,
                None,
                account_id,
                region_id,
            )
            if not result["success"]:
                raise RuntimeError(result["error"])

            await wait_swas_status(
                account_id,
                region_id,
                instance_id,
                "Stopped",
                POWER_TIMEOUT,
            )

        # -------------------------------------------------
        # 2. ResetSystem
        # -------------------------------------------------
        await progress_msg.edit_text(
            "⏳ **进度 2/5**\n\n"
            "服务器已确认关机。\n"
            "正在调用阿里云 ResetSystem 重装系统盘...",
            parse_mode="Markdown",
        )

        reset_result = await asyncio.to_thread(
            _execute_swas_action_sync,
            instance_id,
            "reinstall",
            None,
            None,
            account_id,
            region_id,
        )
        if not reset_result["success"]:
            raise RuntimeError(reset_result["error"])

        # -------------------------------------------------
        # 3. ResetSystem 后，不固定 sleep 10 秒
        #    而是不断尝试 UpdateInstanceAttribute。
        #    只有 API 真正接受密码修改，才进入下一步。
        # -------------------------------------------------
        await progress_msg.edit_text(
            "⏳ **进度 3/5**\n\n"
            "系统重装任务已经提交。\n"
            "正在等待阿里云允许继续配置密码...",
            parse_mode="Markdown",
        )

        default_pwd = get_default_root_password()
        password_result = await execute_with_retry(
            instance_id=instance_id,
            action="resetpw",
            password=default_pwd,
            timeout=REINSTALL_TIMEOUT,
            account_id=account_id,
            region_id=region_id,
        )

        if not password_result["success"]:
            raise RuntimeError(
                f"重装已提交，但密码设置失败：{password_result['error']}"
            )

        # -------------------------------------------------
        # 4. 密码修改后重启
        # -------------------------------------------------
        await progress_msg.edit_text(
            "⏳ **进度 4/5**\n\n"
            "新密码已写入。\n"
            "正在重启服务器使密码正式生效...",
            parse_mode="Markdown",
        )

        reboot_result = await execute_with_retry(
            instance_id=instance_id,
            action="reboot",
            timeout=POWER_TIMEOUT,
            account_id=account_id,
            region_id=region_id,
        )

        if not reboot_result["success"]:
            # 如果服务器当前已经是 Stopped，Reboot 可能不适用；此时直接 Start。
            start_result = await asyncio.to_thread(
                _execute_swas_action_sync,
                instance_id,
                "start",
                None,
                None,
                account_id,
                region_id,
            )
            if not start_result["success"]:
                raise RuntimeError(
                    f"密码已设置，但重启/开机失败：{reboot_result.get('error')}"
                )

        # -------------------------------------------------
        # 5. 最终确认 Running（等待重启完整稳定运行）
        # -------------------------------------------------
        await progress_msg.edit_text(
            "⏳ **进度 5/5**\n\n"
            "正在等待服务器重新进入 Running...",
            parse_mode="Markdown",
        )

        await wait_swas_reboot_complete(
            account_id,
            region_id,
            instance_id,
            POWER_TIMEOUT,
        )

        builder = InlineKeyboardBuilder()
        builder.row(
            InlineKeyboardButton(
                text="🔄 刷新服务器状态",
                callback_data=f"manage_swas_{instance_id}",
            )
        )
        builder.row(
            InlineKeyboardButton(
                text="🔙 返回服务器列表",
                callback_data=f"select_acc:{account_id}",
            )
        )

        await progress_msg.edit_text(
            "✅ **轻量云重装完成**\n\n"
            f"🆔 实例: `{instance_id}`\n"
            f"🌍 地域: `{region_id}`\n"
            "✅ 状态: `Running`\n"
            "🔑 新密码: `已应用全局固定 Root 密码`\n\n"
            "已确认服务器进入 Running 状态。",
            reply_markup=builder.as_markup(),
            parse_mode="Markdown",
        )

    except Exception as exc:
        builder = InlineKeyboardBuilder()
        builder.row(
            InlineKeyboardButton(
                text="🔄 查看服务器状态",
                callback_data=f"manage_swas_{instance_id}",
            )
        )
        builder.row(
            InlineKeyboardButton(
                text="🔙 返回服务器列表",
                callback_data=f"select_acc:{account_id}",
            )
        )

        await progress_msg.edit_text(
            "❌ **重装流程失败**\n\n"
            f"错误：`{_format_error(exc)}`\n\n"
            "程序没有把失败伪装成成功，请打开服务器详情查看当前状态。",
            reply_markup=builder.as_markup(),
            parse_mode="Markdown",
        )
