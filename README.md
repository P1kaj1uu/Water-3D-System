# 澜境 · 水利数字孪生综合态势平台

澜境是一个面向水库运行、防洪调度、工程运维、智能巡检、供水配置和应急处置的本地数字孪生系统。

项目后端仅使用 Python 标准库，提供线程安全的业务状态仓库、领域算法、HTTP API 和 SQLite 业务台账；前端使用原生 JavaScript、Three.js 与 ECharts 构建三维水库场景及六个业务专题。页面中的水情、调度、工单、巡检、供水和事件数据均已接入后端接口。

## 快速启动

项目无需安装 Python 第三方依赖：

```bash
python3 app.py
```

浏览器访问 <http://127.0.0.1:8000>。

如果 8000 端口已被占用，可以通过环境变量修改监听地址和端口：

```bash
WATER_TWIN_HOST=127.0.0.1 WATER_TWIN_PORT=8765 python3 app.py
```

首次打开页面需要联网加载 Three.js、ECharts 和在线字体。业务 API、算法计算及 SQLite 持久化均在本地运行。

## 已实现功能

### 三维综合态势

- 程序化生成山体、水库、河道、坝体、五孔溢洪闸、泵站和监测设施
- 实景融合、夜间巡检和降雨模拟三种显示模式
- 水体、站点、风险、流场及降雨图层独立控制
- 工程定位、自动巡航、测距、缩放和全屏显示
- 实时水位、入出库流量、库容、雨量、闸门状态和设备在线率刷新
- 24 小时趋势详情、告警筛选及告警确认处置

### 防洪预报调度

- 水位—库容曲线双向插值
- 前期影响雨量、分层产流和三角单位线汇流
- Muskingum 河道洪水演进和逐时水量平衡
- 小雨、中雨、大雨及极端降雨场景
- 五孔闸门水力能力、对称启闭及单步变化约束
- 均衡泄洪、预泄腾库、下游安全优先、发电协同方案比选
- 动态展示预报洪峰、起调水位、累计雨量、推荐方案和调度步骤
- 调度简报、会商纪要、执行票及控制指令状态机

### 工程运维与巡检

- 关键资产健康度及设备运行状态评估
- 工单创建、接单、处理、复核、完成和关闭
- 巡检任务创建、派发、执行、暂停、复核和完成
- 检查点结果、测量值和缺陷等级上报
- 重大缺陷自动生成运维工单
- 根据健康度、运行周期、缺陷和未结工单生成检修优先计划
- 聚合展示资产、检修、工单、巡检和活动事件指标
- 自动生成交接班摘要、未闭环事项及接班确认清单

### 水雨情与数据质量

- 水库、水文站和雨量站实时数据查询
- 逐时洪水、水位和降雨预报
- 完整性、时效性、物理范围、质量标识和空间一致性诊断
- 页面动态展示测站列表、数据质量分数及预报过程
- UTF-8 BOM 水情 CSV 报表导出

### 供水配置

- 城镇生活、乡村生活、工业、农业和生态需水预测
- 温度、降雨、工作日和节假日需求修正
- 可供水量、备用水量、最大下泄量和生态基流约束
- 优先保障生活与生态刚性需求
- 输水损失、供水保障率、缺水量和综合效益评价
- 正常、枯水和应急供水方案对比
- 前端供水看板展示六个用水户的实际分配结果

### 应急与安全管理

- 库水位、洪水涨势、下游河道、坝体渗流、变形和机电设备风险评估
- 闸门卡阻、全厂失电、极端降雨和通信中断应急完备性校核
- 设备故障、水污染、大坝安全和通信中断事件建档
- I—IV 级事件分级响应
- 事件核实、响应、控制、恢复及关闭状态机
- 强制处置步骤、资源调派、超时检查、处置时间线和复盘结论
- 水情、风险、告警、巡检及工单综合运行日报

## 页面与接口联动

| 页面     | 接口调用                                                                                                          |
| -------- | ----------------------------------------------------------------------------------------------------------------- |
| 综合态势 | `/api/telemetry`、`/api/alerts`、`/api/forecast`、`/api/command`                                                  |
| 防洪调度 | `/api/forecast`、`/api/dispatch/schemes`、`/api/reports/operations`                                               |
| 工程运行 | `/api/operations/overview`、`/api/incidents/dashboard`、`/api/supply/dashboard`、`/api/operations/shift-handover` |
| 水雨情势 | `/api/stations`、`/api/data-quality`、`/api/forecast`、`/api/export/hydrology.csv`                                |
| 智能巡检 | `/api/inspections` 及巡检任务写入接口                                                                             |
| 决策会商 | 预报、调度、风险、会商记录和执行票接口                                                                            |

## 项目结构

```text
Water-3D-System/
├── app.py                    # HTTP 服务、API 路由、错误转换和静态资源入口
├── water_twin/
│   ├── models.py             # 水库、设备、风险、巡检、事件等领域对象
│   ├── hydrology.py          # 水文计算、产汇流、洪水演进和库容换算
│   ├── dispatch.py           # 调度约束、闸门分配、方案模拟及评分
│   ├── risk.py               # 六因子工程安全风险评估
│   ├── quality.py            # 遥测数据质量规则和诊断报告
│   ├── operations.py         # 检修优先级、应急校核及运行日报
│   ├── supply.py             # 需水预测、多约束配水和情景方案比较
│   ├── persistence.py        # SQLite 会商记录及执行票持久化
│   ├── repository.py         # 线程安全状态仓库、状态机和审计记录
│   └── service.py            # 应用服务、输入校验和聚合看板接口
├── static/
│   ├── index.html            # 大屏主体、控制弹窗和会商表单
│   ├── style.css             # 三维大屏、专题页面及业务弹窗样式
│   └── app.js                # 三维场景、图表、交互及 API 联动
├── tests/
│   ├── test_domain.py        # 水文、调度、风险和供水算法测试
│   └── test_service.py       # 仓库、状态机、持久化和服务测试
└── data/                     # 运行后生成的 SQLite 数据目录
```

## API

### 基础监测与分析

| 方法 | 路径                                       | 说明                             |
| ---- | ------------------------------------------ | -------------------------------- |
| GET  | `/api/health`                              | 服务版本、运行时间及组件健康状态 |
| GET  | `/api/telemetry`                           | 实时遥测快照                     |
| GET  | `/api/stations`                            | 测站数据及统计摘要               |
| GET  | `/api/data-quality`                        | 遥测数据质量诊断                 |
| GET  | `/api/forecast?scenario=moderate&hours=24` | 6—72 小时洪水和水位预报          |
| GET  | `/api/risk-assessment?scenario=moderate`   | 六因子综合风险评估               |
| GET  | `/api/assets/health`                       | 关键资产健康状态                 |
| GET  | `/api/audit?limit=50`                      | 操作审计记录                     |

### 防洪调度与控制

| 方法     | 路径                                               | 说明                           |
| -------- | -------------------------------------------------- | ------------------------------ |
| GET      | `/api/dispatch/schemes?scenario=moderate&hours=24` | 调度方案演算和排序             |
| GET      | `/api/dispatch/schemes/{scheme_id}`                | 方案详情及指令序列             |
| POST     | `/api/command`                                     | 提交闸门、泵站、调度或巡检指令 |
| POST     | `/api/commands/{id}/transition`                    | 指令审批、执行和完成回传       |
| GET/POST | `/api/execution-tickets`                           | 执行票查询和预制               |
| POST     | `/api/execution-tickets/{id}/transition`           | 执行票复核、下达及执行流转     |

### 告警、工单与巡检

| 方法     | 路径                                      | 说明                         |
| -------- | ----------------------------------------- | ---------------------------- |
| GET      | `/api/alerts?handled=false`               | 查询全部或待处置告警         |
| POST     | `/api/alerts/{id}/acknowledge`            | 确认处置告警                 |
| GET/POST | `/api/work-orders`                        | 查询和创建工单               |
| PATCH    | `/api/work-orders/{id}`                   | 更新工单状态、进度和备注     |
| GET/POST | `/api/inspections`                        | 查询和创建巡检任务           |
| GET      | `/api/inspections/{id}`                   | 查询巡检任务详情             |
| POST     | `/api/inspections/{id}/transition`        | 巡检任务状态流转             |
| POST     | `/api/inspections/{id}/points/{point_id}` | 上报检查点结果并按需生成工单 |
| GET      | `/api/maintenance/plan`                   | 生成设备检修优先计划         |

### 供水、事件与综合运营

| 方法     | 路径                                             | 说明                           |
| -------- | ------------------------------------------------ | ------------------------------ |
| GET      | `/api/supply/demand-forecast`                    | 多行业逐日需水预测             |
| GET/POST | `/api/supply/plan`                               | 默认或自定义多目标配水计划     |
| GET      | `/api/supply/scenarios`                          | 正常、枯水及应急方案比较       |
| GET      | `/api/supply/dashboard`                          | 供水预测、配水及情景聚合看板   |
| GET/POST | `/api/incidents`                                 | 突发事件查询和上报             |
| GET      | `/api/incidents/{id}`                            | 查询事件详情                   |
| GET      | `/api/incidents/dashboard`                       | 事件分级、超时步骤和处置时间线 |
| POST     | `/api/incidents/{id}/actions/{action_id}`        | 完成事件处置步骤               |
| POST     | `/api/incidents/{id}/resources`                  | 调派应急资源                   |
| POST     | `/api/incidents/{id}/transition`                 | 事件状态流转                   |
| GET      | `/api/emergency/readiness?scenario=extreme_rain` | 应急完备性校核                 |
| GET      | `/api/operations/overview`                       | 综合运营聚合视图               |
| GET      | `/api/operations/shift-handover`                 | 交接班摘要及确认清单           |
| GET      | `/api/reports/operations`                        | 当班运行日报                   |

### 会商与导出

| 方法     | 路径                        | 说明               |
| -------- | --------------------------- | ------------------ |
| GET/POST | `/api/meetings`             | 会商记录查询和保存 |
| POST     | `/api/meetings/{id}/sign`   | 会商记录签发       |
| GET      | `/api/meetings/{id}/report` | 下载会商纪要       |
| GET      | `/api/export/hydrology.csv` | 导出水情 CSV 报表  |

## 请求示例

创建巡检任务：

```bash
curl -X POST http://127.0.0.1:8000/api/inspections \
  -H 'Content-Type: application/json' \
  -d '{
    "title": "溢洪设施班前检查",
    "route_code": "RT-SPILL-01",
    "assignee": "巡检一班",
    "vehicle": "UAV-03",
    "points": [
      {"name": "G01启闭机", "asset_id": "G01", "method": "红外测温"},
      {"name": "消力池", "asset_id": "SPILL-01", "method": "倾斜摄影"}
    ]
  }'
```

生成自定义配水计划：

```bash
curl -X POST http://127.0.0.1:8000/api/supply/plan \
  -H 'Content-Type: application/json' \
  -d '{
    "available_water": 125,
    "reserve_water": 20,
    "maximum_daily_release": 110,
    "demands": {"AGR-NORTH": 42, "IND-PARK": 27}
  }'
```

## 测试

```bash
python3 -m unittest discover -v
node --check static/app.js
python3 -m py_compile app.py water_twin/*.py
```

当前测试集包含 **53 项测试**，覆盖水位库容换算、产汇流、河道演进、闸门约束、调度排序、风险评估、数据质检、供水分配、巡检状态机、事件状态机、指令审批、工单生命周期、会商签发、执行票流转、SQLite 持久化及聚合看板接口。

## 数据与运行说明

- 会商记录和调度执行票保存在 `data/lanjing.db`。
- 设备、工单、告警、巡检和事件状态保存在进程内存中，服务重启后恢复演示基线。
- HTTP 服务使用 `ThreadingHTTPServer`，仓库写操作由可重入锁保护。
- 控制类操作采用状态机校验。闸门页面会在指令完成审批和执行后更新设备状态。
- 系统属于本地演示和算法验证项目，不应直接连接生产闸门、泵站或防洪调度系统。
