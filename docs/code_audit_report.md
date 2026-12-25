# `aaali-s-main` 全仓代码审计与变更对比报告

> [!NOTE]
> - **目标项目目录**：`/Users/x/Documents/反重力练习/aaali-s-main`
> - **当前分支 / 对比基线**：`refactor/p0-hardening @ 3d3f1fb` 对比基线 `main @ 494ef90`（基于上游 `13cd1ff` 快照初始化，**未执行 `git push`**，未改动远端）
> - **审计覆盖范围**：全仓 **94 个非忽略文件**（100% 覆盖，无省略）；相对基线 `494ef90` 共 **92 个变更条目**（`76 新增` + `14 修改` + `2 删除`），4 个未改动文件（`.gitignore`、`README.md`、`handlers/__init__.py`、`handlers/node_actions/__init__.py`）
> - **自动化测试状态**：`python3.12 -m unittest discover -s tests -v` — **67 / 67 全部通过**（`compileall`、`pip check`、`git diff --check 494ef90..HEAD` 均退出码 `0`；全程基于临时 SQLite 与 Mock，**零真实云端扣费调用，零生产库操作**）
> - **敏感信息脱敏说明**：`.env` 已由 `.gitignore` 排除（`git ls-files .env` 为空）；本报告不包含任何真实 Bot Token、阿里云 AK/SK、Root 密码或面板凭据。

---

## 一、文件功能总表（覆盖全部 94 个非忽略文件，无省略）

### 1.1 根目录配置、入口与文档（9 个）

| 文件名 | 核心职责/功能点 | 关键入口（类/函数/路由） | 外部依赖 |
|---|---|---|---|
| [.env.example](file:///Users/x/Documents/反重力练习/aaali-s-main/.env.example) | 环境变量模板（Bot/管理员/DB/初始 AK/固定 Root 密码/3x-ui 固定凭据） | 非代码文件（28 行配置键） | 无 |
| [.gitignore](file:///Users/x/Documents/反重力练习/aaali-s-main/.gitignore) | Git 忽略规则（排除 `.env`、`*.db*`、日志、缓存、备份包等） | 非代码文件（34 行规则） | 无 |
| [README.md](file:///Users/x/Documents/反重力练习/aaali-s-main/README.md) | 早期项目目录简介（仍保留旧结构说明，尚未随分层更新） | 非代码文件（13 行） | 无 |
| [requirements.txt](file:///Users/x/Documents/反重力练习/aaali-s-main/requirements.txt) | Python 运行期第三方依赖清单（已移除 `apscheduler`、`resend`，补齐 `requests`） | 非代码文件（23 行） | 无（依赖声明） |
| [main.py](file:///Users/x/Documents/反重力练习/aaali-s-main/main.py) | 极简应用启动入口（初始化 DB、装配 Dispatcher、启动 Telegram Polling） | `main()`；重导出 `AdminAuthMiddleware`、`build_dispatcher` | `aiogram` |
| [config.py](file:///Users/x/Documents/反重力练习/aaali-s-main/config.py) | 旧配置入口兼容门面（热重载并重导出 `core.config` 与 `core.security`） | 模块级重导出 `BOT_TOKEN`、`ADMIN_ID`、`DB_PATH`、`logger`、`sanitize_text` 等 | 无（经由 `core`） |
| [clean.py](file:///Users/x/Documents/反重力练习/aaali-s-main/clean.py) | 根目录兼容 CLI 入口（代理至 `scripts.clean_business_cli`） | `clean_ghost_instances` | 无（经由 `scripts`） |
| [init_regions.py](file:///Users/x/Documents/反重力练习/aaali-s-main/init_regions.py) | 根目录兼容 CLI 入口（代理至 `scripts.init_regions_cli`） | `REGION_MAP`、`TARGET_REGIONS`、`create_client`、`init_region_for_account`、`run_all` | 无（经由 `scripts`） |
| [sync_assets.py](file:///Users/x/Documents/反重力练习/aaali-s-main/sync_assets.py) | 根目录兼容 CLI 入口（代理至 `scripts.sync_assets_cli`） | `TARGET_REGIONS`、`create_client`、`sync_all_accounts()` | 无（经由 `scripts`） |

### 1.2 `core/` 公共基础层（6 个）

| 文件名 | 核心职责/功能点 | 关键入口（类/函数/路由） | 外部依赖 |
|---|---|---|---|
| [core/__init__.py](file:///Users/x/Documents/反重力练习/aaali-s-main/core/__init__.py) | `core` 包统一导出配置、日志、异常与脱敏工具 | 重导出 `Settings`、`settings`、`logger`、`sanitize_text` 等 | 无 |
| [core/config.py](file:///Users/x/Documents/反重力练习/aaali-s-main/core/config.py) | 集中读取并校验 `.env` 与环境变量（含 3x-ui/Root 固定凭据、弱密码告警） | `Settings`、`load_settings()`、`reload_settings()` | `python-dotenv` (`dotenv`) |
| [core/constants.py](file:///Users/x/Documents/反重力练习/aaali-s-main/core/constants.py) | 权威地域映射表、SWAS/ECS 地域列表、默认镜像/规格/超时与缓存 TTL 常量 | `REGION_MAP`、`ECS_GLOBAL_REGIONS`、`ECS_IAC_REGIONS`、`SWAS_REGIONS`、`BBR_CACHE_TTL_SECONDS` 等 | 无（纯标准库） |
| [core/exceptions.py](file:///Users/x/Documents/反重力练习/aaali-s-main/core/exceptions.py) | 统一业务与集成异常层次定义 | `AppError`、`ConfigError`、`DatabaseError`、`CloudAPIError`、`SSHExecError`、`XUIError`、`OrderConflictError` | 无（纯标准库） |
| [core/logging_setup.py](file:///Users/x/Documents/反重力练习/aaali-s-main/core/logging_setup.py) | 统一日志初始化并强制挂载敏感信息脱敏过滤器 | `setup_logging()`、`get_logger()` | 无（纯标准库） |
| [core/security.py](file:///Users/x/Documents/反重力练习/aaali-s-main/core/security.py) | Token/AK/SK/密码脱敏、日志过滤器与占位符凭据校验 | `SensitiveDataFilter`、`collect_runtime_secrets()`、`sanitize_text()`、`mask_secret()`、`mask_password_short()`、`is_valid_credential()` | 无（纯标准库） |

### 1.3 `db/` 数据访问层（11 个）

| 文件名 | 核心职责/功能点 | 关键入口（类/函数/路由） | 外部依赖 |
|---|---|---|---|
| [db/__init__.py](file:///Users/x/Documents/反重力练习/aaali-s-main/db/__init__.py) | 统一 `db` 包门面，100% 兼容旧 `import db` 全部函数签名与 `DB_PATH` | 重导出 `init_db`、`get_connection`、`db_session` 及 7 个 Repository 函数 | 无（`sqlite3`） |
| [db/connection.py](file:///Users/x/Documents/反重力练习/aaali-s-main/db/connection.py) | SQLite 连接工厂（WAL/`busy_timeout`）、事务上下文管理器及空库防误建守卫 | `get_db_path()`、`get_connection()`、`db_session()`、`guard_against_silent_empty_db()` | 无（`sqlite3`） |
| [db/schema.py](file:///Users/x/Documents/反重力练习/aaali-s-main/db/schema.py) | 全量 8 表 DDL、复合索引、向后兼容增量迁移（如 `instance_type`）与安全首启初始化 | `ensure_billing_orders_table()`、`ensure_xui_panels_table()`、`init_db()` | 无（`sqlite3`） |
| [db/repositories/__init__.py](file:///Users/x/Documents/反重力练习/aaali-s-main/db/repositories/__init__.py) | Repository 子包标识 | 包标识文件 | 无 |
| [db/repositories/account_repo.py](file:///Users/x/Documents/反重力练习/aaali-s-main/db/repositories/account_repo.py) | `cloud_accounts` 与 `account_assets` 表读写（云账号凭据与资产计数） | `list_active_accounts()`、`get_account_credentials()`、`add_cloud_account()`、`upsert_account_assets()`、`increment_running_assets()` | 无（`sqlite3`） |
| [db/repositories/config_repo.py](file:///Users/x/Documents/反重力练习/aaali-s-main/db/repositories/config_repo.py) | `sys_config` 键值配置及全局固定 Root 密码读取/持久化 | `get_sys_config()`、`set_sys_config()`、`get_global_root_password()`、`set_global_root_password()` | 无（`sqlite3`） |
| [db/repositories/custom_server_repo.py](file:///Users/x/Documents/反重力练习/aaali-s-main/db/repositories/custom_server_repo.py) | `custom_servers` 读写并与 `ecs_business`（`instance_type='ssh'`）原子同步 | `add_custom_server()`、`get_custom_server_password()`、`get_custom_server_record()`、`get_all_custom_servers()`、`delete_custom_server()` | 无（`sqlite3`） |
| [db/repositories/instance_repo.py](file:///Users/x/Documents/反重力练习/aaali-s-main/db/repositories/instance_repo.py) | `ecs_business` 业务账期、锚点日、O(1) 定位及凭据联查 | `get_active_servers()`、`get_business_data()`、`update_business_data()`、`get_instance_location()`、`get_instance_credentials_and_region()`、`delete_instance_record()` | 无（`sqlite3`） |
| [db/repositories/order_repo.py](file:///Users/x/Documents/反重力练习/aaali-s-main/db/repositories/order_repo.py) | `billing_orders` 付费订单审计、`BEGIN IMMEDIATE` 原子幂等锁、终态不可变守卫与模糊超时判定 | `is_ambiguous_cloud_error()`、`get_billing_order()`、`find_blocking_order()`、`create_billing_order()`、`claim_billing_order_for_submit()`、`cancel_billing_order()`、`finalize_billing_order()` | 无（`sqlite3`） |
| [db/repositories/panel_repo.py](file:///Users/x/Documents/反重力练习/aaali-s-main/db/repositories/panel_repo.py) | `xui_panels` 面板档案读写，严格保留存量老节点凭据不覆写 | `is_valid_ip()`、`ensure_panel_table()`、`get_panel_record()`、`remember_node_context()`、`save_panel_record()`、`mark_panel_uninstalled()` | 无（`sqlite3`） |
| [db/repositories/template_repo.py](file:///Users/x/Documents/反重力练习/aaali-s-main/db/repositories/template_repo.py) | `launch_templates` 启动模板多账号多地域 CRUD 与状态连表查询 | `add_template()`、`get_template_id()`、`get_all_templates()`、`get_template()`、`list_account_template_status()`、`delete_template()`、`clear_region_templates` | 无（`sqlite3`） |

### 1.4 `integrations/` 第三方集成网关层（10 个）

| 文件名 | 核心职责/功能点 | 关键入口（类/函数/路由） | 外部依赖 |
|---|---|---|---|
| [integrations/__init__.py](file:///Users/x/Documents/反重力练习/aaali-s-main/integrations/__init__.py) | `integrations` 包标识 | 包标识文件 | 无 |
| [integrations/aliyun/__init__.py](file:///Users/x/Documents/反重力练习/aaali-s-main/integrations/aliyun/__init__.py) | 阿里云集成子包标识 | 包标识文件 | 无 |
| [integrations/aliyun/client_factory.py](file:///Users/x/Documents/反重力练习/aaali-s-main/integrations/aliyun/client_factory.py) | 阿里云 ECS/SWAS/CMS SDK 动态客户端工厂（含 AK/SK 非法字符清洗） | `clean_key()`、`create_ecs_client()`、`create_swas_client()`、`create_cms_client()`、`get_account_ecs_client()`、`get_account_swas_client()` | `alibabacloud_tea_openapi`, `alibabacloud_ecs20140526`, `alibabacloud_swas_open20200601`, `alibabacloud_cms20190101` |
| [integrations/aliyun/cms_gateway.py](file:///Users/x/Documents/反重力练习/aaali-s-main/integrations/aliyun/cms_gateway.py) | 阿里云 CMS 云监控普通出网流量查询（支持 `NextToken` 分页与地域端点） | `fetch_ecs_traffic_gb()` | `alibabacloud_cms20190101` |
| [integrations/aliyun/ecs_gateway.py](file:///Users/x/Documents/反重力练习/aaali-s-main/integrations/aliyun/ecs_gateway.py) | 阿里云 ECS 原子操作封装（翻页查询、带 `ClientToken` 创建/续费、启停/重装/改带宽/转按量/释放） | `list_instances_paginated()`、`describe_single_instance()`、`run_instance()`、`renew_instance()`、`stop_instance()`、`start_instance()`、`replace_system_disk()`、`modify_bandwidth()`、`convert_to_postpaid()`、`delete_instance()` | `alibabacloud_ecs20140526` |
| [integrations/aliyun/swas_gateway.py](file:///Users/x/Documents/反重力练习/aaali-s-main/integrations/aliyun/swas_gateway.py) | 阿里云 SWAS 轻量云原子操作封装（列实例、带 `ClientToken` 开机、全端口防火墙放行） | `list_instances()`、`list_instances_with_keys()`、`create_instance()`、`create_allow_all_firewall_rule()` | `alibabacloud_swas_open20200601` |
| [integrations/ssh/__init__.py](file:///Users/x/Documents/反重力练习/aaali-s-main/integrations/ssh/__init__.py) | SSH 集成子包标识 | 包标识文件 | 无 |
| [integrations/ssh/ssh_client.py](file:///Users/x/Documents/反重力练习/aaali-s-main/integrations/ssh/ssh_client.py) | Paramiko SSH 目标解析（支持自定义密码→全局密码回退）、命令执行与 `finally` 强制关闭 | `SSHTarget`、`resolve_ssh_target()`、`ssh_exec_sync()`、`ssh_exec()`、`test_ssh_connection()` | `paramiko` |
| [integrations/xui/__init__.py](file:///Users/x/Documents/反重力练习/aaali-s-main/integrations/xui/__init__.py) | 3x-ui 集成子包标识 | 包标识文件 | 无 |
| [integrations/xui/xui_client.py](file:///Users/x/Documents/反重力练习/aaali-s-main/integrations/xui/xui_client.py) | 3x-ui HTTP + CSRF Token 客户端（支持上下文管理器保证 `requests.Session.close()`） | `XUIClient`（`login_sync`/`login`/`request_json`/`close`/`__enter__`/`__exit__`） | `requests` |

### 1.5 `services/` 纯业务逻辑层（11 个，零 Telegram 依赖）

| 文件名 | 核心职责/功能点 | 关键入口（类/函数/路由） | 外部依赖 |
|---|---|---|---|
| [services/__init__.py](file:///Users/x/Documents/反重力练习/aaali-s-main/services/__init__.py) | `services` 包标识 | 包标识文件 | 无 |
| [services/account_service.py](file:///Users/x/Documents/反重力练习/aaali-s-main/services/account_service.py) | 多云账号管理与全量分页 ECS 资产对账（严格隔离 `instance_type='ecs'` 防误删 SWAS/SSH） | `list_active_accounts()`、`add_cloud_account()`、`sync_all_accounts()`、`sync_all_ecs_assets` | 无（经由 `integrations`/`db`） |
| [services/bbr_service.py](file:///Users/x/Documents/反重力练习/aaali-s-main/services/bbr_service.py) | BBR 拥塞控制探测、5 分钟内存 TTL 缓存与 `sysctl -p` 热加载 | `BBR_CACHE`、`BBR_TEMPLATES`、`check_bbr_status_sync()`、`get_bbr_status_cached()`、`apply_bbr_template_sync()` | 无（经由 `integrations`） |
| [services/billing_service.py](file:///Users/x/Documents/反重力练习/aaali-s-main/services/billing_service.py) | 自然月账期计算、客户顺延续费、锚点日更新与付费订单生命周期封装 | `compute_next_cycle_expire_date()`、`format_reset_day_display()`、`extend_client_expire_one_month()`、`update_billing_anchor_day()`、`create_paid_order()`、`claim_order`、`finalize_order` | `python-dateutil` (`dateutil`) |
| [services/ecs_service.py](file:///Users/x/Documents/反重力练习/aaali-s-main/services/ecs_service.py) | ECS 模板解析、O(1) 单机定位、开通/续费/开关机/改带宽/重装（带超时）/释放编排 | `resolve_launch_template()`、`find_single_ecs_instance()`、`create_ecs_instance()`、`renew_ecs_aliyun()`、`stop_ecs()`、`start_ecs()`、`modify_ecs_bandwidth()`、`release_ecs()`、`reinstall_ecs()` | 无（经由 `integrations`/`db`） |
| [services/node_service.py](file:///Users/x/Documents/反重力练习/aaali-s-main/services/node_service.py) | 托管节点聚合、SSH 验活后新增自定义节点、脚本（BBR/x-ui）状态探测 | `list_managed_nodes()`、`add_verified_custom_ssh_server()`、`remove_custom_ssh_server()`、`probe_node_scripts()` | 无（经由 `integrations`/`db`） |
| [services/panel_service.py](file:///Users/x/Documents/反重力练习/aaali-s-main/services/panel_service.py) | 3x-ui 固定凭据读取、安装/改密命令拼装、协议自动探测与端口避冲突选择 | `get_fixed_panel_credentials()`、`build_setting_command()`、`build_install_command()`、`detect_panel_client()`、`choose_free_inbound_port()` | 无（经由 `integrations`/`db`） |
| [services/region_iac_service.py](file:///Users/x/Documents/反重力练习/aaali-s-main/services/region_iac_service.py) | 阿里云 IaC 地域开荒（幂等创建 VPC/VSwitch/全端口放行安全组/启动模板） | `init_single_region_for_account()`、`run_single_region()`、`run_global_region_bootstrap()`、`run_all_regions` | `alibabacloud_ecs20140526` |
| [services/swas_service.py](file:///Users/x/Documents/反重力练习/aaali-s-main/services/swas_service.py) | SWAS 可重试错误白名单判断、多地域并发拉取与重启后稳定 `Running` 等待 | `is_retryable_reinstall_error()`、`get_default_root_password()`、`fetch_swas_region_instances()`、`fetch_all_swas_for_account()`、`wait_swas_reboot_complete()` | 无（经由 `integrations`/`db`） |
| [services/system_service.py](file:///Users/x/Documents/反重力练习/aaali-s-main/services/system_service.py) | 宿主机探针指标、SQLite 官方热备份、全局 Root 密码管理与脱敏展示 | `collect_host_metrics()`、`create_sqlite_hot_backup()`、`mask_password()`、`get_global_root_password()`、`update_global_root_password()`、`force_clean_region_templates()`、`initialize_database_tables()` | `psutil` |
| [services/traffic_service.py](file:///Users/x/Documents/反重力练习/aaali-s-main/services/traffic_service.py) | 普通流量单位格式化、异步 CMS 流量查询与财务账期汇总条目组装（无风控熔断） | `format_traffic_unit()`、`fetch_instance_traffic_gb_async()`、`build_traffic_summary_items()` | 无（经由 `integrations`/`db`/`services`） |

### 1.6 `bot/` Telegram 表现层（20 个）

| 文件名 | 核心职责/功能点 | 关键入口（类/函数/路由） | 外部依赖 |
|---|---|---|---|
| [bot/__init__.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/__init__.py) | `bot` 包标识 | 包标识文件 | 无 |
| [bot/app.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/app.py) | Dispatcher 装配中心（注册全局 `AdminAuthMiddleware`、脱敏异常拦截器与 8 个子路由） | `build_dispatcher()` | `aiogram` |
| [bot/callbacks.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/callbacks.py) | 全部历史 Callback 前缀与新付费确认前缀注册表、64 字节 UTF-8 长度校验器 | `HISTORICAL_CALLBACK_PREFIXES`、`PAID_CONFIRM_PREFIXES`、`MAX_CALLBACK_BYTES`、`ensure_callback_len()` | 无 |
| [bot/states.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/states.py) | 系统设置 FSM 状态组定义 | `GlobalConfigFSM`、`TemplateFSM` | `aiogram` |
| [bot/middlewares/__init__.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/middlewares/__init__.py) | 中间件子包标识 | 包标识文件 | 无 |
| [bot/middlewares/admin_auth.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/middlewares/admin_auth.py) | 全局外层鉴权中间件（拦截所有非 `ADMIN_ID` 或 `ADMIN_ID==0` 的消息与回调） | `AdminAuthMiddleware` | `aiogram` |
| [bot/keyboards/__init__.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/keyboards/__init__.py) | 键盘子包标识 | 包标识文件 | 无 |
| [bot/keyboards/main_kb.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/keyboards/main_kb.py) | 底部四大功能持久化回复键盘 | `get_main_keyboard()` | `aiogram` |
| [bot/keyboards/system_kb.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/keyboards/system_kb.py) | 系统设置主菜单与分大区启动模板内联键盘（已修 `back_to_sys`） | `get_system_dashboard_kb()`、`get_sys_region_asia_menu()`、`get_sys_region_eu_us_menu()`、`get_sys_region_others_menu()`、`get_sys_region_main_menu()` | `aiogram` |
| [bot/keyboards/traffic_kb.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/keyboards/traffic_kb.py) | 普通流量报表刷新按钮键盘 | `get_traffic_report_kb()` | `aiogram` |
| [bot/keyboards/bbr_kb.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/keyboards/bbr_kb.py) | BBR 网络控制中心内联键盘 | `build_bbr_keyboard()` | `aiogram` |
| [bot/handlers/__init__.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/handlers/__init__.py) | 路由子包标识 | 包标识文件 | 无 |
| [bot/handlers/common.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/handlers/common.py) | `/start` 指令与主菜单欢迎入口 | 路由 `cmd_start`（`CommandStart()`） | `aiogram` |
| [bot/handlers/traffic.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/handlers/traffic.py) | 普通流量与计费大盘展示与刷新（零原始 SQL/SDK，委托 `services.traffic_service`） | `get_progress_bar()`、`fetch_server_total_traffic()`、`generate_traffic_summary()`；路由 `show_traffic_report`、`process_refresh_traffic`（`refresh_traffic_report`） | `aiogram` |
| [bot/handlers/system.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/handlers/system.py) | 系统设置、主机探针、热备份、全局对账、全局密码与 IaC 启动模板交互（17 条路由，零原始 SQL/SDK） | `create_safe_backup_sync()`、`_mask_pwd_display()`；路由 `system_dashboard`、`show_sys_status`、`do_sys_backup`、`execute_sync_assets`、`show_sys_global_config`、`manage_specific_region`、`trigger_single_region_init`、`trigger_global_init`、`execute_force_clean_tpl`、`execute_init_db` 等 | `aiogram` |
| [bot/handlers/bbr.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/handlers/bbr.py) | BBR 控制中心交互（委托 `services.bbr_service`，兼容 3/4 段 `run_sh:bbr:` 回调） | `get_server_ip()`、`get_ssh_pwd()`、`sync_check_bbr_status()`、`get_bbr_status_cached()`、`sync_apply_bbr_script()`；路由 `show_bbr_center`（`run_sh:bbr:`）、`execute_bbr_switch`（`bbr_set:`）、`bbr_noop_handler`（`bbr_noop:`） | `aiogram` |
| [bot/handlers/ecs.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/handlers/ecs.py) | ECS 与云账号标准路由挂载入口 | 重导出 `handlers.server.router` | 无 |
| [bot/handlers/swas.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/handlers/swas.py) | SWAS 标准路由挂载入口 | 重导出 `handlers.swas_action.swas_router` 为 `router` | 无 |
| [bot/handlers/node.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/handlers/node.py) | 节点配置标准路由挂载入口 | 重导出 `handlers.node.router` | 无 |
| [bot/handlers/panel.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/handlers/panel.py) | 3x-ui 面板标准路由挂载入口 | 重导出 `handlers.node_actions.panel_action.router` | 无 |

### 1.7 `handlers/` 历史交互层与兼容门面（10 个）

| 文件名 | 核心职责/功能点 | 关键入口（类/函数/路由） | 外部依赖 |
|---|---|---|---|
| [handlers/__init__.py](file:///Users/x/Documents/反重力练习/aaali-s-main/handlers/__init__.py) | `handlers` 包标识 | 空文件 | 无 |
| [handlers/common.py](file:///Users/x/Documents/反重力练习/aaali-s-main/handlers/common.py) | 兼容门面（转发 `bot.handlers.common` 与 `integrations.aliyun.client_factory`） | `get_dynamic_ecs_client()`；重导出 `router`、`get_main_keyboard`、`cmd_start` | 无（经由 `bot`/`integrations`） |
| [handlers/traffic.py](file:///Users/x/Documents/反重力练习/aaali-s-main/handlers/traffic.py) | 兼容门面（重导出 `bot.handlers.traffic` 全部路由与符号） | 重导出 `router`、`REFRESH_CALLBACK`、`show_traffic_report`、`generate_traffic_summary`、`process_refresh_traffic` | 无（经由 `bot`） |
| [handlers/system.py](file:///Users/x/Documents/反重力练习/aaali-s-main/handlers/system.py) | 兼容门面（模块级绑定 `bot.handlers.system`） | `sys.modules[__name__] = bot.handlers.system` | 无（经由 `bot`） |
| [handlers/node_actions/__init__.py](file:///Users/x/Documents/反重力练习/aaali-s-main/handlers/node_actions/__init__.py) | `node_actions` 子包标识 | 空文件 | 无 |
| [handlers/node_actions/bbr_action.py](file:///Users/x/Documents/反重力练习/aaali-s-main/handlers/node_actions/bbr_action.py) | 兼容门面（模块级绑定 `bot.handlers.bbr`） | `sys.modules[__name__] = bot.handlers.bbr` | 无（经由 `bot`） |
| [handlers/server.py](file:///Users/x/Documents/反重力练习/aaali-s-main/handlers/server.py) | 多阿里云账号 CRUD、ECS 列表/详情/付费二次确认与幂等开通及续费、开关机/重装/释放/改带宽/账单锚点日（32 条路由） | FSM：`ServerManagement`、`CloudAccountStates`、`ServerFSM`；核心函数：`create_ecs_instance_sync()`、`get_single_instance_sync()`、`get_real_traffic_gb()`、`_ask_ecs_renew_confirm()`、`process_confirm_billing_order()`（`pay_cf:`）、`process_cancel_billing_order()`（`pay_cc:`）、`execute_power_stop/start`、`execute_reinstall`、`execute_release`、`execute_renew_all/ali/client` 等 | `aiogram`, `alibabacloud_ecs20140526`, `alibabacloud_swas_open20200601`, `alibabacloud_cms20190101`, `alibabacloud_tea_openapi`, `python-dateutil` |
| [handlers/swas_action.py](file:///Users/x/Documents/反重力练习/aaali-s-main/handlers/swas_action.py) | SWAS 轻量云开通二次确认与幂等、详情渲染、开关机/重启/改密、重装状态机与重试轮询（11 条路由，已移除释放按钮） | FSM：`SwasFSM`；核心函数：`get_default_root_password()`、`_is_retryable_reinstall_error()`、`wait_swas_status()`、`wait_swas_reboot_complete()`、`_create_swas_sync()`、`render_swas_detail_message()`、`swas_confirm_create_order()`（`swas_pay_cf:`）、`swas_cancel_create_order()`（`swas_pay_cc:`）、`handle_swas_reinstall_confirm()` 等 | `aiogram`, `alibabacloud_swas_open20200601`, `alibabacloud_tea_openapi` |
| [handlers/node.py](file:///Users/x/Documents/反重力练习/aaali-s-main/handlers/node.py) | 节点配置中心（ECS/SWAS/自定义 SSH 节点清单、SSH 连通性验证新增/删除、脚本探活、紧凑 `swas_setup:`/`run_sh:` 入口，12 条路由） | FSM：`AddServerFSM`；核心函数：`get_servers_data()`、`build_servers_keyboard()`、`check_all_scripts_status()`、`test_ssh_connection()`、`fetch_all_swas_concurrently()`；路由：`show_node_list`、`show_script_options`、`expand_swas_nodes`、`show_swas_script_options`、`add_custom_server_*`、`process_del_custom_server`、`handle_ignore_click` | `aiogram`, `alibabacloud_swas_open20200601`, `alibabacloud_tea_openapi`, `paramiko` |
| [handlers/node_actions/panel_action.py](file:///Users/x/Documents/反重力练习/aaali-s-main/handlers/node_actions/panel_action.py) | 3x-ui 面板全流程管控（安装/卸载/固定凭据配置/老节点兼容/Reality/MTProto/自定义入站/改 Tag/落地代理/入站流量清零/删除，22 条路由） | FSM：`PanelFSM`、`OutboundFSM`；核心函数：`_get_xui_fixed_credentials()`、`remember_node_context()`、`detect_xui_client()`、`choose_free_port()`、`install_xui()`、`show_unified_panel`（`run_sh:xui:`）、`cb_install`、`cb_add_reality`、`cb_add_mtp`、`cb_outbound_*`、`cb_reset_traffic`（`pn:rst:`）、`cb_delete_inbound` 等 | `aiogram`, `paramiko`, `requests` |

### 1.8 `scripts/` 独立运维 CLI 层（4 个）

| 文件名 | 核心职责/功能点 | 关键入口（类/函数/路由） | 外部依赖 |
|---|---|---|---|
| [scripts/__init__.py](file:///Users/x/Documents/反重力练习/aaali-s-main/scripts/__init__.py) | `scripts` 包标识 | 包标识文件 | 无 |
| [scripts/clean_business_cli.py](file:///Users/x/Documents/反重力练习/aaali-s-main/scripts/clean_business_cli.py) | 交互式二次确认（输入 `YES`）清空 `ecs_business` 并先 `commit()` 再 `VACUUM` | `clean_ghost_instances()` | 无（经由 `db`） |
| [scripts/init_regions_cli.py](file:///Users/x/Documents/反重力练习/aaali-s-main/scripts/init_regions_cli.py) | 多账号多地域阿里云 IaC 开荒 CLI（委托 `services.region_iac_service`） | `create_client()`、`init_region_for_account()`、`run_all()` | 无（经由 `services`/`integrations`） |
| [scripts/sync_assets_cli.py](file:///Users/x/Documents/反重力练习/aaali-s-main/scripts/sync_assets_cli.py) | 全局 ECS 资产分页对账 CLI（委托 `services.account_service`） | `create_client()`、`sync_all_accounts()` | 无（经由 `services`/`integrations`） |

### 1.9 `tests/` 自动化测试套件（13 个，共 67 条用例全部通过）

| 文件名 | 核心职责/功能点 | 关键入口（类/函数/路由） | 外部依赖 |
|---|---|---|---|
| [tests/test_batch1_security_config.py](file:///Users/x/Documents/反重力练习/aaali-s-main/tests/test_batch1_security_config.py) | Batch 1 安全与配置测试（鉴权、DB 初始化防覆盖、空库守卫、脱敏、无硬编码密码） | `TestBatch1SecurityAndConfig`（8 用例） | 测试内桩 Stub（`aiogram` 模拟） |
| [tests/test_batch2_billing_safety.py](file:///Users/x/Documents/反重力练习/aaali-s-main/tests/test_batch2_billing_safety.py) | Batch 2 付费安全与幂等测试（ECS/SWAS 二次确认、并发抢锁、`UNKNOWN` 阻断） | `TestBatch2BillingSafety`（5 用例） | 测试内桩 Stub |
| [tests/test_batch3_core_fixes.py](file:///Users/x/Documents/反重力练习/aaali-s-main/tests/test_batch3_core_fixes.py) | Batch 3 核心修复测试（节点 `NameError`、BBR 回调与 SSH 关闭、SWAS 冻结对象、面板连接关闭与老凭据保留） | `TestBatch3CoreFixes`（6 用例）、`_install_stubs()` | 测试内桩 Stub |
| [tests/test_batch4_cleanup.py](file:///Users/x/Documents/反重力练习/aaali-s-main/tests/test_batch4_cleanup.py) | Batch 4 废弃功能清理回归（确认无 `tasks`/风控/催费/Resend/SWAS 释放，保留普通流量与 `pn:rst:`） | `TestBatch4DeprecatedCleanup`（5 用例） | 无（纯标准库 `ast`） |
| [tests/test_batch5_p1_fixes.py](file:///Users/x/Documents/反重力练习/aaali-s-main/tests/test_batch5_p1_fixes.py) | Batch 5 P1 修复测试（150 台翻页与类型隔离、`VACUUM`、`back_to_sys`、O(1) 查单机、SWAS 菜单回退、端口避冲突） | `TestBatch5P1Fixes`（6 用例） | 测试内桩 Stub |
| [tests/test_batch6_0_swas_reinstall.py](file:///Users/x/Documents/反重力练习/aaali-s-main/tests/test_batch6_0_swas_reinstall.py) | Batch 6.0 SWAS 重装 4 项修复回归测试 | `TestBatch60SwasReinstallFixes`（4 用例） | 测试内桩 Stub |
| [tests/test_batch6_1_core.py](file:///Users/x/Documents/反重力练习/aaali-s-main/tests/test_batch6_1_core.py) | Batch 6.1 `core/` 边界与 `config.py` 门面一致性测试 | `TestBatch61CoreModule`（2 用例） | 测试内桩 Stub |
| [tests/test_batch6_2_db.py](file:///Users/x/Documents/反重力练习/aaali-s-main/tests/test_batch6_2_db.py) | Batch 6.2 `db/` 老库增量迁移、Repository CRUD 与零向上依赖测试 | `TestBatch62DbModule`（2 用例） | 测试内桩 Stub |
| [tests/test_batch6_3_integrations.py](file:///Users/x/Documents/反重力练习/aaali-s-main/tests/test_batch6_3_integrations.py) | Batch 6.3 `integrations/` 边界、密钥清洗、CMS 分页与 `XUIClient` 释放测试 | `TestBatch63IntegrationsModule`（4 用例） | 测试内桩 Stub |
| [tests/test_batch6_4_services.py](file:///Users/x/Documents/反重力练习/aaali-s-main/tests/test_batch6_4_services.py) | Batch 6.4 `services/` 零 `aiogram` 依赖与核心业务服务单测 | `TestBatch64ServicesModule`（5 用例） | 测试内桩 Stub |
| [tests/test_batch6_5_bot.py](file:///Users/x/Documents/反重力练习/aaali-s-main/tests/test_batch6_5_bot.py) | Batch 6.5 `bot/` 装配、回调 64B 校验、薄 `main.py` 与零原始 SQL/SDK 审计 | `TestBatch65BotModule`（5 用例） | 测试内桩 Stub |
| [tests/test_batch6_6_architecture.py](file:///Users/x/Documents/反重力练习/aaali-s-main/tests/test_batch6_6_architecture.py) | Batch 6.6 全仓 DFS 循环依赖检测、单向分层校验、无空 `jobs/`、CLI 与回调闭合性审计 | `TestBatch66ArchitectureAndScripts`（6 用例） | 无（纯标准库 `ast`） |
| [tests/test_batch7_qa_suite.py](file:///Users/x/Documents/反重力练习/aaali-s-main/tests/test_batch7_qa_suite.py) | Batch 7 综合 QA 回归套件（DB 耐久/备份、10 线程并发/断连/重启付费、Telegram 64B/`answer()`、ECS/SSH/3x-ui Mock） | `TestBatch7QASuite`（9 用例） | 测试内桩 Stub |

---

## 二、变更对比表（相对基线 `494ef90`，覆盖全部 92 个新增/修改/删除文件）

### 2.1 删除文件（2 个）

| 文件名 | 变更类型 | 行为与逻辑差异 | 风险点 |
|---|---|---|---|
| `db.py` | **删除** | 原 350 行单文件迁移拆分为 `db/` 包（`connection.py`、`schema.py` + 7 个 Repository），由 `db/__init__.py` 100% 承接旧 `import db` 接口（消除包与同名模块遮蔽） | **DB 迁移/路径**：生产实际 `DB_PATH` 未确认，需部署时显式配置 `.env` 中 `DB_PATH`，切勿让程序误落到默认相对路径 |
| `tasks.py` | **删除** | 按业务决议彻底删除 `traffic_monitor_job`（80% 预警/95% 自动熔断关机）与 `daily_billing_check_job`（每日 10:00 账单催费） | 无历史遗留调用（已在 `test_batch4_cleanup.py` 固化静态检查）；若未来需新增定时任务应独立评估，不再恢复旧逻辑 |

### 2.2 修改文件（14 个）

| 文件名 | 变更类型 | 行为与逻辑差异 | 风险点 |
|---|---|---|---|
| [main.py](file:///Users/x/Documents/反重力练习/aaali-s-main/main.py) | **修改** | 从 62 行精简至 26 行；移除 `APScheduler` 与 `tasks`；将 `AdminAuthMiddleware` 与 `build_dispatcher` 抽至 `bot/` 并保留同名重导出 | **鉴权**：依赖 `config.ADMIN_ID` 正确配置（为 `0` 时默认拒绝全部用户，属 fail-closed 安全策略，但配置错误会导致管理员自身被拦截） |
| [config.py](file:///Users/x/Documents/反重力练习/aaali-s-main/config.py) | **修改** | 从 51 行改为 25 行门面；移除 `RESEND_API_KEY`/`RECIPIENT`；新增 `GLOBAL_ROOT_PASSWORD` 与 `XUI_*` 固定配置项；接入 `core.config` 热重载与日志脱敏 | **配置**：生产部署必须在 `.env` 补齐 `GLOBAL_ROOT_PASSWORD` 与强口令 `XUI_DEFAULT_PASSWORD`，否则新装节点会报错或触发弱密码告警 |
| [requirements.txt](file:///Users/x/Documents/反重力练习/aaali-s-main/requirements.txt) | **修改** | 移除 `apscheduler` 与 `resend`，补齐此前缺失的 `requests>=2.31.0` | **依赖环境**：本地离线环境未装真实包，目标生产环境升级前需运行 `pip install -r requirements.txt` 并实测兼容 |
| [clean.py](file:///Users/x/Documents/反重力练习/aaali-s-main/clean.py) | **修改** | 从 45 行精简为 8 行入口，委托 `scripts/clean_business_cli.py`；修复旧版在未提交事务内执行 `VACUUM` 报错的 BUG | **数据高危**：交互清空 `ecs_business` 不可逆，仅限人工确认后使用 |
| [init_regions.py](file:///Users/x/Documents/反重力练习/aaali-s-main/init_regions.py) | **修改** | 从 341 行精简为 31 行入口，委托 `scripts/init_regions_cli.py` → `services/region_iac_service.py`；去除硬编码 `/srv/Ali/bot_data.db` 与硬编码 Root 密码 | **安全组策略**：按业务要求保留 `all -1/-1` 全端口公网放行，存在公网暴露面风险（属已确认业务策略） |
| [sync_assets.py](file:///Users/x/Documents/反重力练习/aaali-s-main/sync_assets.py) | **修改** | 从 148 行精简为 20 行入口，委托 `scripts/sync_assets_cli.py` → `services/account_service.py`；新增 `next_token` 全量翻页、仅删 `instance_type='ecs'` 幽灵记录、移除硬编码路径与 stdout 劫持 | **DB 迁移**：依赖 `ecs_business.instance_type` 列（已在 `init_db()` 增量迁移，旧库升级前须先备份） |
| [handlers/common.py](file:///Users/x/Documents/反重力练习/aaali-s-main/handlers/common.py) | **修改** | 从 63 行精简为 12 行兼容门面；`/start` 与主键盘迁至 `bot/handlers/common.py`，`get_dynamic_ecs_client` 代理至 `integrations.aliyun.client_factory` | 无新增风险 |
| [handlers/traffic.py](file:///Users/x/Documents/反重力练习/aaali-s-main/handlers/traffic.py) | **修改** | 从 430 行精简为 22 行兼容门面，主体迁至 `bot/handlers/traffic.py` + `services/traffic_service.py`；删除 80%/95% 阈值设置与「查看全部节点」(`mgui_action`)，保留普通流量展示与刷新 | **计量口径**：`cms_gateway.py` 改为分页取数，尚未在真实非生产 ECS 上与阿里云账单实机比对 |
| [handlers/system.py](file:///Users/x/Documents/反重力练习/aaali-s-main/handlers/system.py) | **修改** | 从 572 行精简为 6 行模块别名，主体迁至 `bot/handlers/system.py` + `services/system_service.py`；修复 `sys_main` 死按钮为 `back_to_sys`、消除 `sys.stdout` 劫持与同步阻塞事件循环、移除硬编码密码回显 | **后台任务**：`asyncio.create_task` 执行单地域/全局开荒，Bot 进程重启时任务中断（幂等可重跑） |
| [handlers/node_actions/bbr_action.py](file:///Users/x/Documents/反重力练习/aaali-s-main/handlers/node_actions/bbr_action.py) | **修改** | 从 296 行精简为 6 行模块别名，主体迁至 `bot/handlers/bbr.py` + `services/bbr_service.py`；兼容 3/4 段 `run_sh:bbr:` 回调、统一由 `integrations.ssh` 保证 Paramiko 关闭 | **并发缓存**：`BBR_CACHE` 为进程内字典，多进程部署下不共享（单进程 Polling 无影响） |
| [handlers/server.py](file:///Users/x/Documents/反重力练习/aaali-s-main/handlers/server.py) | **修改** | 1790 → 1892 行；删除 Resend 邮箱验证码、ECS 流量限额与重置；新增 ECS 开通/全部续费/仅阿里云续费二次确认、`billing_orders` 原子锁、`ClientToken`、`RequestId` 与断连不覆写 `SUCCESS`；新增 O(1) 查单机、180s 重装关机超时、6 个动作入口 `callback.answer()` 与错误脱敏 | **并发/资源泄漏（残留）**：文件中仍有 8 处旧 `sqlite3.connect`（第 67、230、266、367、559、644、1083、1722 行）未全部包进 `try/finally` 或 `db.db_session()`，异常时可能延迟释放连接；文件体量仍大（1892 行），尚未完全抽薄至 `services/ecs_service.py` |
| [handlers/swas_action.py](file:///Users/x/Documents/反重力练习/aaali-s-main/handlers/swas_action.py) | **修改** | 1550 → 1759 行；移除 SWAS 释放按钮与硬编码 Root 密码；新增 SWAS 开通二次确认与 `billing_orders` 幂等锁；修复 `CallbackQuery.data` 冻结修改崩溃与重复 `answer()`；整合 `fix/swas-reinstall-flow` 4 项修复（收敛可重试错误、`wait_swas_reboot_complete` 15s+3 次 Running、显式透传 `account_id`/`region_id`）；修复 `swas_navigate_menus` 回退状态 | **实机未测**：4 项重装修复及 SWAS 创建幂等仅经 Mock 回归，尚未在真实 SWAS 实例实测；文件体量仍大（1759 行），`get_single_swas_sync` 仍直连 `sqlite3.connect`（已加 `try/finally`） |
| [handlers/node.py](file:///Users/x/Documents/反重力练习/aaali-s-main/handlers/node.py) | **修改** | 597 → 613 行；补齐 Router 级 `ADMIN_ID` 过滤；修复 `show_script_options` `NameError: acc_id`；`run_sh:` 与 `swas_setup:` 均压缩为 ≤64B 紧凑 3 段回调并向下兼容老 4 段；新增 `handle_ignore_click` 与 SSH `finally: close()` | **资源泄漏（残留）**：第 124、254 行两处 `sqlite3.connect` 未包 `try/finally`；`SWAS_LOADING_ACCOUNTS` 为内存集合（单进程安全） |
| [handlers/node_actions/panel_action.py](file:///Users/x/Documents/反重力练习/aaali-s-main/handlers/node_actions/panel_action.py) | **修改** | 1399 → 1188 行；移除重复定义的 `SSHTarget`/`XUIClient`/SQLite 建表代码，统一代理至 `db.repositories.panel_repo`、`integrations.ssh`、`integrations.xui`；集中读取固定 3x-ui 凭据且绝不覆写老节点；修复自定义 SSH 密码解析、端口避冲突、`requests.Session` 关闭、重复 `answer()` 与 `show_unified_panel` 即时应答；清理 20 行尾部空白 | **版本兼容**：默认仍锁定 `v3.5.0`；新版本（如 `v3.13.0`）兼容性尚未在实机验证；面板 HTTPS 校验当前沿用 `verify=False`（自签证书场景） |

### 2.3 新增文件（76 个）

| 文件名 | 变更类型 | 行为与逻辑差异（新增职责） | 风险点 |
|---|---|---|---|
| [.env.example](file:///Users/x/Documents/反重力练习/aaali-s-main/.env.example) | **新增** | 提供全量脱敏环境变量模板，避免在源码硬编码凭据 | 生产部署需确保真实 `.env` 权限为 `600` |
| [core/__init__.py](file:///Users/x/Documents/反重力练习/aaali-s-main/core/__init__.py) | **新增** | 统一导出 `core` 基础能力 | 无 |
| [core/config.py](file:///Users/x/Documents/反重力练习/aaali-s-main/core/config.py) | **新增** | 实现 `Settings` 数据类、`load_settings`、`reload_settings` 与弱密码告警 | 环境变量变更需重启进程（测试中需 `reload`） |
| [core/constants.py](file:///Users/x/Documents/反重力练习/aaali-s-main/core/constants.py) | **新增** | 收敛所有地域、默认镜像/规格、轮询超时与 BBR TTL 常量 | 镜像 ID 随阿里云下线可能失效，需定期核对 |
| [core/exceptions.py](file:///Users/x/Documents/反重力练习/aaali-s-main/core/exceptions.py) | **新增** | 定义 7 个分层异常类 | 无 |
| [core/logging_setup.py](file:///Users/x/Documents/反重力练习/aaali-s-main/core/logging_setup.py) | **新增** | 统一 `logging` 配置并挂载 `SensitiveDataFilter` | 若第三方库绕过 root handler 直接 `print`，仍需调用 `sanitize_text` |
| [core/security.py](file:///Users/x/Documents/反重力练习/aaali-s-main/core/security.py) | **新增** | 实现正则表达式+运行期密钥值双重脱敏与占位符 AK/SK 识别 | 短于 6 字符的弱密码不会被值匹配替换（已限制密码至少 8 位） |
| [db/__init__.py](file:///Users/x/Documents/反重力练习/aaali-s-main/db/__init__.py) | **新增** | 替代原 `db.py` 成为统一包入口，保持全部旧函数兼容 | 无（已验证零循环依赖） |
| [db/connection.py](file:///Users/x/Documents/反重力练习/aaali-s-main/db/connection.py) | **新增** | 封装 `get_connection`（WAL+`busy_timeout=5000`）、`db_session` 事务提交/回滚与 `guard_against_silent_empty_db` 防误建空库守卫 | **DB 迁移**：若生产确实迁路径，须移除旧路径或显式配置 `DB_PATH` 以通过守卫 |
| [db/schema.py](file:///Users/x/Documents/反重力练习/aaali-s-main/db/schema.py) | **新增** | 统一 8 表建表、复合索引与增量列迁移（`instance_type`），空表才从 env 写入账号 #1 | **DB 迁移**：首次对真实生产库执行前必须先做离线备份 |
| [db/repositories/__init__.py](file:///Users/x/Documents/反重力练习/aaali-s-main/db/repositories/__init__.py) | **新增** | Repository 子包初始化 | 无 |
| [db/repositories/account_repo.py](file:///Users/x/Documents/反重力练习/aaali-s-main/db/repositories/account_repo.py) | **新增** | 账号与资产统计 CRUD | AK/SK 在 SQLite 中明文存储（沿用原设计，依赖宿主机磁盘权限保护） |
| [db/repositories/config_repo.py](file:///Users/x/Documents/反重力练习/aaali-s-main/db/repositories/config_repo.py) | **新增** | `sys_config` 与全局固定 Root 密码优先级（DB → `.env`）读取 | 全局固定密码明文存库（已确认业务模式） |
| [db/repositories/custom_server_repo.py](file:///Users/x/Documents/反重力练习/aaali-s-main/db/repositories/custom_server_repo.py) | **新增** | 自定义 SSH 节点增删查并同步写入 `ecs_business.instance_type='ssh'` | 同上，SSH 密码存库依赖宿主机隔离 |
| [db/repositories/instance_repo.py](file:///Users/x/Documents/反重力练习/aaali-s-main/db/repositories/instance_repo.py) | **新增** | `ecs_business` 查询、白名单字段更新（防动态列名 SQL 注入）与 O(1) 定位 | 无（已用字段白名单防 SQL 注入） |
| [db/repositories/order_repo.py](file:///Users/x/Documents/反重力练习/aaali-s-main/db/repositories/order_repo.py) | **新增** | `billing_orders` 订单表、`BEGIN IMMEDIATE` 原子抢锁、`UNKNOWN` 阻断与 `SUCCESS`/`CANCELLED` 终态不可变保护 | **账单幂等**：`UNKNOWN` 订单需人工核实阿里云账单后手工解锁（暂未提供 Bot 内解锁按钮，属防误操作设计） |
| [db/repositories/panel_repo.py](file:///Users/x/Documents/反重力练习/aaali-s-main/db/repositories/panel_repo.py) | **新增** | `xui_panels` 读写与 `remember_node_context` 无损上下文记忆（通过 `sys.modules.get("db")` 避免循环导入） | 面板密码明文存库（沿用原表结构以保持老节点兼容） |
| [db/repositories/template_repo.py](file:///Users/x/Documents/反重力练习/aaali-s-main/db/repositories/template_repo.py) | **新增** | `launch_templates` 读写与按地域联查所有活跃账号状态 | 无 |
| [integrations/__init__.py](file:///Users/x/Documents/反重力练习/aaali-s-main/integrations/__init__.py) | **新增** | 集成层包标识 | 无 |
| [integrations/aliyun/__init__.py](file:///Users/x/Documents/反重力练习/aaali-s-main/integrations/aliyun/__init__.py) | **新增** | 阿里云子包标识 | 无 |
| [integrations/aliyun/client_factory.py](file:///Users/x/Documents/反重力练习/aaali-s-main/integrations/aliyun/client_factory.py) | **新增** | 统一构造 ECS/SWAS/CMS Client 并正则清洗 AK/SK 空白与非字母数字 | 无 |
| [integrations/aliyun/cms_gateway.py](file:///Users/x/Documents/反重力练习/aaali-s-main/integrations/aliyun/cms_gateway.py) | **新增** | 带 `NextToken` 分页的 CMS `InternetOut` 只读查询 | **未实机校验**：返回字段 `Sum`/`Value`/`Average` 取值口径需在真实 ECS 核对 |
| [integrations/aliyun/ecs_gateway.py](file:///Users/x/Documents/反重力练习/aaali-s-main/integrations/aliyun/ecs_gateway.py) | **新增** | ECS SDK 原子操作与 `ClientToken` 透传 | 仅 Mock 覆盖，未对真实阿里云 API 联调 |
| [integrations/aliyun/swas_gateway.py](file:///Users/x/Documents/反重力练习/aaali-s-main/integrations/aliyun/swas_gateway.py) | **新增** | SWAS SDK 原子操作与 `TCP+UDP 1/65535` 放行 | 仅 Mock 覆盖；全端口放行存在暴露面风险（业务已确认） |
| [integrations/ssh/__init__.py](file:///Users/x/Documents/反重力练习/aaali-s-main/integrations/ssh/__init__.py) | **新增** | SSH 子包标识 | 无 |
| [integrations/ssh/ssh_client.py](file:///Users/x/Documents/反重力练习/aaali-s-main/integrations/ssh/ssh_client.py) | **新增** | 统一 SSH 目标解析、密码回退与 `finally: close()` | 沿用 `AutoAddPolicy()`（未做 SSH HostKey 钉扎，存在中间人风险） |
| [integrations/xui/__init__.py](file:///Users/x/Documents/反重力练习/aaali-s-main/integrations/xui/__init__.py) | **新增** | 3x-ui 子包标识 | 无 |
| [integrations/xui/xui_client.py](file:///Users/x/Documents/反重力练习/aaali-s-main/integrations/xui/xui_client.py) | **新增** | 3x-ui HTTP+CSRF 客户端上下文管理器，保证 `Session.close()` | 沿用 `verify=False` 跳过 HTTPS 证书校验 |
| [services/__init__.py](file:///Users/x/Documents/反重力练习/aaali-s-main/services/__init__.py) | **新增** | 业务服务层包标识 | 无 |
| [services/account_service.py](file:///Users/x/Documents/反重力练习/aaali-s-main/services/account_service.py) | **新增** | 分页全局 ECS 资产对账与幽灵清理（类型隔离） | 单事务逐地域 `commit()`，跨多账号时耗时较长（调用方需 `to_thread`） |
| [services/bbr_service.py](file:///Users/x/Documents/反重力练习/aaali-s-main/services/bbr_service.py) | **新增** | BBR 状态探活、TTL 缓存与热重载 | 远端内核不支持目标 qdisc 时返回提示并刷缓存 |
| [services/billing_service.py](file:///Users/x/Documents/反重力练习/aaali-s-main/services/billing_service.py) | **新增** | 账期计算与付费订单编排 | 无 |
| [services/ecs_service.py](file:///Users/x/Documents/反重力练习/aaali-s-main/services/ecs_service.py) | **新增** | 纯业务 ECS 生命周期编排 | 目前 `handlers/server.py` 仍保留部分自实现逻辑，后续可逐步委托至本文件 |
| [services/node_service.py](file:///Users/x/Documents/反重力练习/aaali-s-main/services/node_service.py) | **新增** | 纯业务节点聚合与脚本探测 | 同上，`handlers/node.py` 后续可进一步委托 |
| [services/panel_service.py](file:///Users/x/Documents/反重力练习/aaali-s-main/services/panel_service.py) | **新增** | 纯业务 3x-ui 固定凭据、安装命令与无冲突选端口 | 同上，`panel_action.py` 后续可进一步委托 |
| [services/region_iac_service.py](file:///Users/x/Documents/反重力练习/aaali-s-main/services/region_iac_service.py) | **新增** | 纯业务 VPC/VSwitch/SG/启动模板开荒 | `user_data` 含全局 Root 密码的 Base64 脚本（阿里云控制台实例元数据可见，属原业务模式） |
| [services/swas_service.py](file:///Users/x/Documents/反重力练习/aaali-s-main/services/swas_service.py) | **新增** | 纯业务 SWAS 并发拉取、重试判定与重启稳定等待 | 同上，`handlers/swas_action.py` 后续可进一步委托 |
| [services/system_service.py](file:///Users/x/Documents/反重力练习/aaali-s-main/services/system_service.py) | **新增** | 宿主机探针、SQLite 热备份与全局密码管理 | 备份期间依赖宿主机临时磁盘空间 |
| [services/traffic_service.py](file:///Users/x/Documents/反重力练习/aaali-s-main/services/traffic_service.py) | **新增** | 普通流量报表聚合与格式化 | 依赖 CMS 查询耗时（外层已加 20s 超时保护） |
| [bot/__init__.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/__init__.py) | **新增** | Telegram 表现层包标识 | 无 |
| [bot/app.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/app.py) | **新增** | 统一装配 `Dispatcher`、`AdminAuthMiddleware`、脱敏错误处理器与 8 个子路由 | 无 |
| [bot/callbacks.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/callbacks.py) | **新增** | 历史与新增 Callback 前缀总清单及 64B 校验 | 无 |
| [bot/states.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/states.py) | **新增** | 集中 `GlobalConfigFSM`、`TemplateFSM` | 其余大文件内 FSM 暂保留原位以兼容旧导入 |
| [bot/middlewares/__init__.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/middlewares/__init__.py) | **新增** | 中间件子包标识 | 无 |
| [bot/middlewares/admin_auth.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/middlewares/admin_auth.py) | **新增** | 外层 `AdminAuthMiddleware` 全局鉴权 | `ADMIN_ID` 为 0 时拒绝全部请求 |
| [bot/keyboards/__init__.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/keyboards/__init__.py) | **新增** | 键盘子包标识 | 无 |
| [bot/keyboards/main_kb.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/keyboards/main_kb.py) | **新增** | 主回复键盘构建器 | 无 |
| [bot/keyboards/system_kb.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/keyboards/system_kb.py) | **新增** | 系统设置与分大区模板键盘构建器 | 无 |
| [bot/keyboards/traffic_kb.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/keyboards/traffic_kb.py) | **新增** | 普通流量报表键盘构建器 | 无 |
| [bot/keyboards/bbr_kb.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/keyboards/bbr_kb.py) | **新增** | BBR 控制键盘构建器 | 无 |
| [bot/handlers/__init__.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/handlers/__init__.py) | **新增** | 路由子包标识 | 无 |
| [bot/handlers/common.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/handlers/common.py) | **新增** | `/start` 薄路由 | 无 |
| [bot/handlers/traffic.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/handlers/traffic.py) | **新增** | 普通流量大盘薄路由 | 无 |
| [bot/handlers/system.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/handlers/system.py) | **新增** | 系统设置薄路由（17 路由，全委托 `services/` 与 `db/`） | 无 |
| [bot/handlers/bbr.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/handlers/bbr.py) | **新增** | BBR 薄路由（3 路由，全委托 `services.bbr_service`） | 无 |
| [bot/handlers/ecs.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/handlers/ecs.py) | **新增** | 挂载 `handlers.server.router` | 继承 `handlers/server.py` 风险 |
| [bot/handlers/swas.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/handlers/swas.py) | **新增** | 挂载 `handlers.swas_action.swas_router` | 继承 `handlers/swas_action.py` 风险 |
| [bot/handlers/node.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/handlers/node.py) | **新增** | 挂载 `handlers.node.router` | 继承 `handlers/node.py` 风险 |
| [bot/handlers/panel.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/handlers/panel.py) | **新增** | 挂载 `handlers.node_actions.panel_action.router` | 继承 `handlers/node_actions/panel_action.py` 风险 |
| [scripts/__init__.py](file:///Users/x/Documents/反重力练习/aaali-s-main/scripts/__init__.py) | **新增** | CLI 脚本包标识 | 无 |
| [scripts/clean_business_cli.py](file:///Users/x/Documents/反重力练习/aaali-s-main/scripts/clean_business_cli.py) | **新增** | 安全清库 CLI（先 `commit` 后 `VACUUM`） | 不可逆删除，需人工输入 `YES` |
| [scripts/init_regions_cli.py](file:///Users/x/Documents/反重力练习/aaali-s-main/scripts/init_regions_cli.py) | **新增** | 地域开荒 CLI 入口 | 无 |
| [scripts/sync_assets_cli.py](file:///Users/x/Documents/反重力练习/aaali-s-main/scripts/sync_assets_cli.py) | **新增** | 资产对账 CLI 入口 | 无 |
| [tests/test_batch1_security_config.py](file:///Users/x/Documents/反重力练习/aaali-s-main/tests/test_batch1_security_config.py) | **新增** | Batch 1 自动化测试 | 使用 Mock Stub，不等同真机联调 |
| [tests/test_batch2_billing_safety.py](file:///Users/x/Documents/反重力练习/aaali-s-main/tests/test_batch2_billing_safety.py) | **新增** | Batch 2 自动化测试 | 同上 |
| [tests/test_batch3_core_fixes.py](file:///Users/x/Documents/反重力练习/aaali-s-main/tests/test_batch3_core_fixes.py) | **新增** | Batch 3 自动化测试 | 同上 |
| [tests/test_batch4_cleanup.py](file:///Users/x/Documents/反重力练习/aaali-s-main/tests/test_batch4_cleanup.py) | **新增** | Batch 4 自动化测试 | 同上 |
| [tests/test_batch5_p1_fixes.py](file:///Users/x/Documents/反重力练习/aaali-s-main/tests/test_batch5_p1_fixes.py) | **新增** | Batch 5 自动化测试 | 同上 |
| [tests/test_batch6_0_swas_reinstall.py](file:///Users/x/Documents/反重力练习/aaali-s-main/tests/test_batch6_0_swas_reinstall.py) | **新增** | Batch 6.0 自动化测试 | 同上 |
| [tests/test_batch6_1_core.py](file:///Users/x/Documents/反重力练习/aaali-s-main/tests/test_batch6_1_core.py) | **新增** | Batch 6.1 自动化测试 | 同上 |
| [tests/test_batch6_2_db.py](file:///Users/x/Documents/反重力练习/aaali-s-main/tests/test_batch6_2_db.py) | **新增** | Batch 6.2 自动化测试 | 同上 |
| [tests/test_batch6_3_integrations.py](file:///Users/x/Documents/反重力练习/aaali-s-main/tests/test_batch6_3_integrations.py) | **新增** | Batch 6.3 自动化测试 | 同上 |
| [tests/test_batch6_4_services.py](file:///Users/x/Documents/反重力练习/aaali-s-main/tests/test_batch6_4_services.py) | **新增** | Batch 6.4 自动化测试 | 同上 |
| [tests/test_batch6_5_bot.py](file:///Users/x/Documents/反重力练习/aaali-s-main/tests/test_batch6_5_bot.py) | **新增** | Batch 6.5 自动化测试 | 同上 |
| [tests/test_batch6_6_architecture.py](file:///Users/x/Documents/反重力练习/aaali-s-main/tests/test_batch6_6_architecture.py) | **新增** | Batch 6.6 全仓架构与循环依赖测试 | 同上 |
| [tests/test_batch7_qa_suite.py](file:///Users/x/Documents/反重力练习/aaali-s-main/tests/test_batch7_qa_suite.py) | **新增** | Batch 7 综合 QA 回归套件 | 同上 |

---

## 三、重点文件逐个拆解（旧逻辑 → 新逻辑）

### 3.1 `main.py` + `bot/app.py` + `bot/middlewares/admin_auth.py`
- **旧逻辑（`494ef90:main.py` `main()`）**：
  - 直接在 `main()` 内实例化 `Dispatcher()`，**无任何全局鉴权中间件**（导致未加 router filter 的 `node.py`、`bbr_action.py` 等可被非管理员访问）。
  - `@dp.error()` 直接 `print(f"...{event.exception}")`，存在明文泄漏 Token/AK/密码风险。
  - 启动 `AsyncIOScheduler()` 定时执行 `tasks.traffic_monitor_job`（每 30 分钟）与 `tasks.daily_billing_check_job`（每日 10:00）。
- **新逻辑（[main.py](file:///Users/x/Documents/反重力练习/aaali-s-main/main.py) `main()`、[bot/app.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/app.py) `build_dispatcher()`、[bot/middlewares/admin_auth.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/middlewares/admin_auth.py) `AdminAuthMiddleware`）**：
  - `main.py` 缩减为 26 行纯启动入口，仅调用 `init_db()`、`Bot(token=config.BOT_TOKEN)`、`build_dispatcher()`、`start_polling(bot)`。
  - `build_dispatcher()` 在 `dp.message.outer_middleware` 与 `dp.callback_query.outer_middleware` 挂载全局 `AdminAuthMiddleware`（非 `ADMIN_ID` 或 `ADMIN_ID==0` 一律拒绝并记录告警，回调返回 `"⛔ 无权操作"`）。
  - `@dp.error()` 通过 `core.security.sanitize_text()` 脱敏后记录 `logger.error`。
  - 彻底移除 `APScheduler` 与 `tasks.py`。

### 3.2 `config.py` → `core/config.py`、`core/security.py`、`core/logging_setup.py`、`core/constants.py`
- **旧逻辑（`494ef90:config.py`）**：
  - 仅加载 `BOT_TOKEN`、`ADMIN_ID`、`RESEND_API_KEY`、`RECIPIENT`、`DB_PATH`。
  - 无日志脱敏过滤器；全局 Root 密码与 3x-ui 默认账密散落硬编码在 `db.py`、`init_regions.py`、`handlers/server.py`、`handlers/swas_action.py`、`handlers/node_actions/panel_action.py` 等多处源码。
- **新逻辑（[core/config.py](file:///Users/x/Documents/反重力练习/aaali-s-main/core/config.py) `load_settings()`/`reload_settings()`、[core/security.py](file:///Users/x/Documents/反重力练习/aaali-s-main/core/security.py) `SensitiveDataFilter`/`sanitize_text()`、[config.py](file:///Users/x/Documents/反重力练习/aaali-s-main/config.py)）**：
  - 移除 `RESEND_API_KEY`/`RECIPIENT`；集中读取 `GLOBAL_ROOT_PASSWORD`、`XUI_TARGET_VERSION`（默认 `v3.5.0`）、`XUI_DEFAULT_USERNAME`/`PASSWORD`/`PORT`/`BASE_PATH`，并对弱/空 `XUI_DEFAULT_PASSWORD` 输出警告。
  - `core/logging_setup.py` 为全局 logger 挂载 `SensitiveDataFilter`，自动脱敏运行期密钥与 Token/AK 模式。
  - 根 `config.py` 保留为 100% 兼容门面，确保旧模块 `import config` / `importlib.reload(config)` 行为不变。

### 3.3 `db.py`（已删）→ `db/` 包（`connection.py`、`schema.py`、7 个 Repository）
- **旧逻辑（`494ef90:db.py` `init_db()`、`get_connection()`）**：
  - `init_db()` 硬编码写入明文默认密码至 `sys_config`，硬编码 `load_dotenv("/srv/Ali/.env")`，且每次启动无条件执行 `REPLACE INTO cloud_accounts (id, ...) VALUES (1, '默认主账号', ?, ?, 1)`——若 `.env` 缺失或为占位符，**直接覆盖破坏生产主账号 #1**。
  - 无 `billing_orders` 订单表、无 `ecs_business.instance_type` 列、无 `db_session()` 上下文管理器、无空库防误建守卫。
- **新逻辑（[db/schema.py](file:///Users/x/Documents/反重力练习/aaali-s-main/db/schema.py) `init_db()`、[db/connection.py](file:///Users/x/Documents/反重力练习/aaali-s-main/db/connection.py) `db_session()`/`guard_against_silent_empty_db()`、[db/repositories/order_repo.py](file:///Users/x/Documents/反重力练习/aaali-s-main/db/repositories/order_repo.py)）**：
  - `guard_against_silent_empty_db()`：未显式配置 `DB_PATH` 且目标库不存在、而历史路径（`/srv/Ali/bot_data.db` 等）存在时，拒绝静默新建空库。
  - `init_db()`：开启 WAL + `busy_timeout=5000`；仅在 `cloud_accounts` 为空且 `.env` 含有效非占位 AK/SK 时写入账号 #1，**永不覆写已有账号**；对 `ecs_business` 增量添加 `instance_type` 列并自动将 `ssh_%` 标为 `'ssh'`；建 `billing_orders` 表与复合索引 `idx_billing_orders_dedup_status`、`idx_ecs_business_acc_region`。
  - `order_repo.py`：`claim_billing_order_for_submit()` 采用 `BEGIN IMMEDIATE` 原子锁保证同一订单高并发下仅放行 1 次；`finalize_billing_order()` 强制 `WHERE order_id = ? AND status NOT IN ('SUCCESS', 'CANCELLED')`，终态不可逆。
  - [db/__init__.py](file:///Users/x/Documents/反重力练习/aaali-s-main/db/__init__.py) 重导出全部历史 `db.*` 函数，外部零破坏。

### 3.4 `handlers/server.py`
- **旧逻辑（`494ef90:handlers/server.py`）**：
  - `execute_run_instances()` 开服前依赖 Resend 邮箱验证码（`send_email_async`、`waiting_for_code`），验证后直接扣费无二次确认与 `ClientToken`。
  - `execute_renew_all()`/`execute_renew_ali()` 点击即调用 `RenewInstance` 扣费，无确认页、无并发锁、无超时 `UNKNOWN` 保护。
  - `get_single_instance_sync()` 无 DB 提示，每次盲扫全账号 × 17 地域；`execute_reinstall()` `while True` 关机轮询无超时上限；存在 `ask_traffic_limit`/`receive_traffic_limit`/`process_set_traffic`（流量限额与重置）；多处动作回调未调用 `callback.answer()`。
- **新逻辑（[handlers/server.py](file:///Users/x/Documents/反重力练习/aaali-s-main/handlers/server.py)）**：
  - 彻底移除 Resend 邮箱验证码及 ECS 流量限额/重置函数，保留普通流量展示、客户续费与修改账单锚点日（`input_resetday_`）。
  - `execute_run_instances()` 与 `_ask_ecs_renew_confirm()` 统一先落库 `billing_orders` 并展示二次确认页（`pay_cf:`/`pay_cc:`），由 `process_confirm_billing_order()` 原子抢锁并携带 `client_token` 调用云端，记录 `RequestId`/`OrderId`；云端成功后再独立 `try/except` 刷新 Telegram UI，断连不覆写 `SUCCESS`；超时标 `UNKNOWN` 阻断重下单。
  - `get_single_instance_sync()` 改为先查 `ecs_business` O(1) 直达目标 `(account_id, region_id)`，未命中再回退扫描；`execute_reinstall()` 增加 180 秒关机超时；补齐 `execute_power_stop`/`start`/`reinstall`/`release`/`set_bandwidth_fixed`/`renew_client` 即时 `callback.answer()` 与异常脱敏。

### 3.5 `handlers/swas_action.py`
- **旧逻辑（`494ef90:handlers/swas_action.py`）**：
  - `swas_execute_create()` 选完套餐直接调用 `CreateInstances` 扣费；硬编码全局 Root 密码；提供 SWAS「释放服务器」按钮。
  - `handle_swas_power_action()`/`handle_swas_reset_password()` 直接修改冻结对象 `callback.data = ...`（aiogram v3 Pydantic Frozen 崩溃）且重复 `callback.answer()`。
  - `_is_retryable_reinstall_error()` 误包含 `"requestid"` 导致所有阿里云错误均被死循环重试；重装重启后缺少稳定运行等待；`swas_navigate_menus()` 未覆盖 `waiting_for_plan` 状态。
- **新逻辑（[handlers/swas_action.py](file:///Users/x/Documents/反重力练习/aaali-s-main/handlers/swas_action.py)）**：
  - 移除 SWAS 释放按钮与硬编码密码（改走 `get_default_root_password()` 读取 `db.get_global_root_password()`）。
  - `swas_execute_create()` 改为生成确认单（`swas_pay_cf:`/`swas_pay_cc:`），由 `swas_confirm_create_order()` 原子抢锁、携带 `ClientToken` 开通并放行全端口防火墙 `TCP+UDP 1/65535`，UI 回显异常不破坏 `SUCCESS` 审计记录。
  - 新增 `render_swas_detail_message()` 彻底消除对冻结 `CallbackQuery.data` 的赋值与重复 `answer()`；修复 `swas_navigate_menus()` 支持 `waiting_for_plan` 回退。
  - 整合 `fix/swas-reinstall-flow` 4 项修复：`_is_retryable_reinstall_error()` 移除 `"requestid"` 并补充 `InvalidOperation.Conflict`、`wait_swas_reboot_complete()` 强制等待 ≥15s 且连续 3 次 `Running`、显式透传 `account_id`/`region_id`。

### 3.6 `handlers/node.py`、`handlers/node_actions/bbr_action.py`、`handlers/node_actions/panel_action.py`
- **旧逻辑**：
  - `handlers/node.py`：缺少 Router 级 `ADMIN_ID` 过滤；`show_script_options()` 引用未定义变量 `acc_id` 必抛 `NameError`；`swas_setup:{acc_id}:{id}:{ip}` 与 `run_sh:xui:{id}:{ip}:swas:{acc_id}` 均可能超过 Telegram 64 字节上限；`test_ssh_connection()` 异常时未关闭 Paramiko 客户端。
  - `handlers/node_actions/bbr_action.py`：`show_bbr_center()` 强拆 4 段回调而 `node.py` 发 3 段导致必报“数据异常”；SSH 连接异常未在 `finally` 关闭。
  - `handlers/node_actions/panel_action.py`：重复定义 `SSHTarget`/`XUIClient` 及多处裸 `sqlite3.connect` 泄漏、`requests.Session` 未关闭；自定义 SSH 节点未优先读 `custom_servers` 密码；硬编码弱口令；`choose_free_port()` 未规避已占用端口；`show_unified_panel` 未先应答回调。
- **新逻辑**：
  - [handlers/node.py](file:///Users/x/Documents/反重力练习/aaali-s-main/handlers/node.py)：加 `ADMIN_ID` 过滤；修复 `NameError`；`run_sh:` 与 `swas_setup:` 均改为紧凑 3 段（≤48B），IP 与返回路由预存至 `xui_panels`（同时兼容历史 4 段回调）；SSH 均在 `finally` 关闭。
  - [bot/handlers/bbr.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/handlers/bbr.py)（原 `bbr_action.py` 转为门面）：兼容 3/4 段 `run_sh:bbr:` 回调，底层完全委托 `services/bbr_service.py` 与 `integrations/ssh/ssh_client.py`。
  - [handlers/node_actions/panel_action.py](file:///Users/x/Documents/反重力练习/aaali-s-main/handlers/node_actions/panel_action.py)：数据库操作全部委托 `db/repositories/panel_repo.py`、SSH 委托 `integrations/ssh/ssh_client.py`、HTTP/CSRF 委托 `integrations/xui/xui_client.py`；新增 `remember_node_context()` 保护存量老节点凭据不覆写；新装节点读取集中固定凭据；`choose_free_port()` 校验已有入站端口避冲突；`show_unified_panel` 入口即应答；保留 `pn:rst:` 入站流量清零。

### 3.7 `handlers/traffic.py`、`handlers/system.py`、`sync_assets.py`、`init_regions.py`、`clean.py`
- **旧逻辑**：
  - `handlers/traffic.py`（430 行）：混杂 80%/95% 阈值配置 FSM、`mgui_action` 查看全部节点死入口、裸 `sqlite3.connect` 查密钥与同步 CMS 查询。
  - `handlers/system.py`（572 行）：直接调用阻塞 `psutil.cpu_percent` 与 `sync_assets` 并劫持全局 `sys.stdout`；返回按钮写死失效 `sys_main`；硬编码默认密码。
  - `sync_assets.py`（148 行）：`page_size=100` 无翻页（超 100 台会误删本地记录），且清理幽灵时未区分 `instance_type` 会误删 SWAS 记录；硬编码 `/srv/Ali/bot_data.db`。
  - `init_regions.py`（341 行）：硬编码 `/srv/Ali/bot_data.db` 与明文 Root 密码。
  - `clean.py`（45 行）：`DELETE` 后未先 `commit()` 直接执行 `VACUUM` 抛 `OperationalError`。
- **新逻辑**：
  - `handlers/traffic.py` 与 `handlers/system.py` 均重构为薄门面，主体分别迁移至 [bot/handlers/traffic.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/handlers/traffic.py)（委托 `services/traffic_service.py`）和 [bot/handlers/system.py](file:///Users/x/Documents/反重力练习/aaali-s-main/bot/handlers/system.py)（委托 `services/system_service.py`、`account_service.py`、`region_iac_service.py`），零原始 SQL/SDK，修复 `back_to_sys`、消除 `sys.stdout` 劫持、改为异步线程池执行并脱敏回显密码。
  - `sync_assets.py` / `init_regions.py` / `clean.py` 均瘦身为薄 CLI 入口，分别委托 `scripts/` 与 `services/`；对账改为 `next_token` 全量翻页且仅清理 `COALESCE(instance_type,'ecs')='ecs'` 幽灵 ECS；`clean_business_cli.py` 先 `commit()` 再 `VACUUM`。

---

## 四、明确标注“未确认项”（绝不猜测）

以下事项基于当前本地仓库与离线环境**无法确认**，明确标注为 **未确认**：

1. **基线 `494ef90` 之前的上游历史行为（未确认）**：当前本地 Git 仓库由下载快照 `13cd1ff` 初始化为单一基线 Commit `494ef90`（`main`），不包含 `13cd1ff` 之前的上游提交日志，因此无法确认 `494ef90` 中已存在文件在更早版本的演进意图；其中 `.gitignore` 是建立本地基线 `494ef90` 时随基线一并加入的，原始上游快照 `13cd1ff` 中不存在该文件。
2. **线上生产环境当前实际运行版本与差异（未确认）**：无法访问生产服务器，无法确认线上正在运行的代码是否严格等于 `13cd1ff`、是否曾在线上直接手工改过文件或部署过 `fix/swas-reinstall-flow`。
3. **生产真实 `DB_PATH` 及现网表数据形态（未确认）**：尚未确认生产实际读写的 SQLite 路径是 `/srv/Ali/bot_data.db`、`/srv/aali/bot_data.db` 还是其他路径，亦无法确认生产库中是否存在历史脏数据或非标准列定义。
4. **真实第三方运行时依赖行为（未确认）**：本机 `/Users/x/.local/bin/python3.12` 为离线环境，未安装 `requirements.txt` 中的任何第三方包（`aiogram`、`alibabacloud_*`、`paramiko`、`psutil`、`requests`、`python-dateutil`、`python-dotenv`、`uvloop`）；全部 67 条自动化测试均基于离线 Mock Stub 通过，真实依赖版本间的运行期兼容尚未实测。
5. **真实阿里云 ECS/SWAS/CMS、真实 SSH、真实 3x-ui（含新稳定版）与真实 Telegram 界面行为（未确认）**：
   - `integrations/aliyun/cms_gateway.py` 的 `InternetOut` 返回值（`Sum`/`Value`/`Average`）与阿里云真实账单流量的精确口径尚未在实机 ECS 核对；
   - `fix/swas-reinstall-flow` 4 项修复及 SWAS 创建/改密/重装流程尚未在真实 SWAS 实例验证；
   - `MHSanaei/3x-ui` 新稳定版本（高于 `v3.5.0`）对本仓库登录、CSRF、Reality、MTProto、落地代理与 `resetTraffic` 接口的实机兼容性尚未验证；
   - 全部 Telegram 按钮与消息排版尚未通过真实测试 Bot Token 在 Telegram 客户端点击验收。
