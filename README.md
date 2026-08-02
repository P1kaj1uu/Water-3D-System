# 澜境 · 水利数字孪生综合态势平台

面向水库运行管理、防洪会商和工程巡检的本地数字孪生演示系统。项目采用 Python 标准库提供业务 API，前端使用 Three.js 和 ECharts 完成三维场景与专题可视化。

## 启动方式

```bash
python3 app.py
```

浏览器访问 <http://127.0.0.1:8000>。首次打开需要联网加载 Three.js、ECharts 和页面字体，后端无需安装第三方依赖。

## 核心能力

- 三维水库、山体、坝体、五孔溢洪闸、泵站、监测塔和动态水体场景
- 实时水位、流量、库容、发电、雨情、水质和设备在线率遥测
- 水位—库容曲线插值、前期影响雨量、分层产流和三角单位线汇流
- Muskingum 河道洪水演进及逐时水库水量平衡计算
- 五孔闸门水力能力计算、对称启闭分配和单步动作幅度约束
- 均衡泄洪、预泄腾库、下游安全优先、发电协同四套方案自动比选
- 库水位、洪水涨势、下游河道、坝体渗流、变形和机电设备六类风险评估
- 告警确认、工单创建与流转、控制指令复核状态机、完整操作审计
- 会商记录草拟与签发、调度执行票复核下达、SQLite 持久化业务台账
- 遥测完整性、时效性、物理范围、质量标识和空间一致性自动诊断
- 水情 CSV 报表导出，以及小雨、中雨、大雨、极端降雨四种会商场景

## 业务专题

1. 综合态势：流域三维总览、工程状态、风险告警、闸泵联合调度。
2. 防洪调度：洪水演进、控制断面、调度指令链和方案过程线。
3. 工程运行：坝体监测剖面、资产健康度、运维工单和传感器完整率。
4. 水雨情势：雷达降雨、水文站监测、面雨量过程和五日预报。
5. 智能巡检：无人机任务、重点视频、缺陷识别与闭环统计。
6. 决策会商：实时调用预报、调度和风险模型，完成多方案对比与操作留痕。

## 项目结构

```text
Water-3D-System/
├── app.py                    # HTTP 服务、路由、参数校验与静态资源入口
├── water_twin/
│   ├── models.py             # 水库、闸泵、预报、风险、工单等领域对象
│   ├── hydrology.py          # 水文计算、洪水预报和库容换算
│   ├── dispatch.py           # 调度约束、闸门分配与方案评分
│   ├── risk.py               # 多因子工程安全风险评估
│   ├── quality.py            # 遥测数据质量规则与诊断报告
│   ├── persistence.py        # SQLite 会商及执行票持久化
│   ├── repository.py         # 线程安全状态仓库和审计日志
│   └── service.py            # 面向接口层的应用服务
├── static/
│   ├── index.html            # 大屏结构和业务入口
│   ├── style.css             # 全套响应式可视化样式
│   └── app.js                # 三维场景、图表、交互及接口联动
└── tests/                    # 领域算法和业务状态回归测试
```

## 主要接口

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/api/telemetry` | 实时遥测快照 |
| GET | `/api/stations` | 测站数据及完整率统计 |
| GET | `/api/forecast?scenario=moderate&hours=24` | 逐时洪水与水位预报 |
| GET | `/api/dispatch/schemes` | 四套调度方案演算与排序 |
| GET | `/api/risk-assessment` | 六因子综合风险评估 |
| GET | `/api/assets/health` | 关键资产健康状态 |
| GET | `/api/data-quality` | 遥测数据质量诊断 |
| GET/POST/PATCH | `/api/work-orders` | 工单查询、创建和流转 |
| GET/POST | `/api/meetings` | 会商记录查询与保存 |
| POST | `/api/meetings/{id}/sign` | 会商记录签发 |
| GET | `/api/meetings/{id}/report` | 下载会商纪要 |
| GET/POST | `/api/execution-tickets` | 调度执行票查询与预制 |
| POST | `/api/execution-tickets/{id}/transition` | 执行票复核、下达和执行流转 |
| POST | `/api/command` | 提交闸泵、调度或巡检指令 |
| POST | `/api/commands/{id}/transition` | 指令审批、执行和完成回传 |
| POST | `/api/alerts/{id}/acknowledge` | 告警处置确认 |
| GET | `/api/audit` | 操作审计记录 |
| GET | `/api/export/hydrology.csv` | 导出水情报表 |

## 自动化测试

```bash
python3 -m unittest discover -v
node --check static/app.js
```

测试覆盖水位库容换算、产汇流、河道演算、闸门约束、调度排序、风险阈值、数据质检、指令状态机、工单生命周期、会商签发、执行票流转和数据导出。业务算法与界面代码均为可运行实现。
