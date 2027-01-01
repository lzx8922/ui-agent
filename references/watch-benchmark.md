# UI-Agent v1.9.0 事件等待对照实验

2027-01-01，Windows 双屏，Python 3.9，tiktoken 0.11.0，o200k_base。使用同一份非激活 Win32 测试程序，40 个 STATIC 加一个根节点。比较 v1.8.0 发布包（9fc856f）与本版的受限 MCP 树读取函数。直接调用进程内 t_tree，未经过网络、模型或 JSON-RPC 传输。每版先单独建立一次基线，不计入后续等待。

|六轮合计或中位数|v1.8.0 轮询|v1.9.0 等待|减少|
|---|---:|---:|---:|
|工具调用|28|6|78.57%|
|控件树遍历|28|18|35.71%|
|参数与输出 Token|1272|357|71.93%|
|变化检测耗时中位数（4 次）|388.9 ms|268.0 ms|31.09%|

两轮保持静止，四轮在开始后约 1.12、1.46、1.25 和 1.74 秒更新首个控件名称。每轮等待预算 2 秒。旧版每次返回后等 200 ms 再查，最后一次休眠不超过剩余预算。新版只发一次带 wait_change=2 的请求，内部首次检查、事件唤醒或定时复查都会重新遍历。四次更新各观测到一次事件唤醒，两轮静止均返回 SAME。两版均正确识别四次 DELTA。

从发送测试窗口更新消息前到工具返回计时，包含写入、调度、读取和清理。第 4 号试验新版 305.1 ms，旧版 276.2 ms。等待预算不硬中断进行中的 COM 调用。注册前的变化或缺少事件的控件可能要等定时复查，短暂变化可能漏掉。只检查一次时请省略等待参数。

Token 计入每次紧凑 JSON 参数和返回文本，统一把参数内的句柄替换成 123456，保留实际游标。两版各自创建窗口，游标不同，重复试验可能有小幅波动。数字仅适用于该轮询策略和测试负载，不代表总账单、CPU 占用或所有应用的延迟。

## 复现

在本版仓库根目录使用 Windows PowerShell，准备项目依赖、tiktoken 和本地 o200k_base 编码缓存。将 v1.8.0 包解压到独立目录。脚本只改自身测试窗口，使用临时配置。

```powershell
$env:BENCH_SCRIPTS = "C:\baseline\ui-agent\scripts"
python -B scripts/tests/benchmark_watch.py poll
Remove-Item Env:BENCH_SCRIPTS
python -B scripts/tests/benchmark_watch.py watch
```

## 原始输出

wakes 统计事件对象返回真的次数，walks 统计 observe 调用，elapsed_ms 为整轮耗时，detection_ms 为更新检测耗时。序号从 0 开始。

```text
version mode trial calls walks wakes tokens elapsed_ms detection_ms result
1.8.0 poll 0 5 5 0 235 2097.5 - SAME
1.8.0 poll 1 4 4 0 204 1556.3 403.6 DELTA
1.8.0 poll 2 5 5 0 224 2253.9 728.2 DELTA
1.8.0 poll 3 5 5 0 210 2036.9 - SAME
1.8.0 poll 4 4 4 0 186 1554.9 276.2 DELTA
1.8.0 poll 5 5 5 0 213 2140.7 374.2 DELTA
version mode trial calls walks wakes tokens elapsed_ms detection_ms result
1.9.0 watch 0 1 3 0 49 2091.1 - SAME
1.9.0 watch 1 1 3 1 68 1377.9 238.8 DELTA
1.9.0 watch 2 1 3 1 65 1751.8 257.7 DELTA
1.9.0 watch 3 1 3 0 44 2129.6 - SAME
1.9.0 watch 4 1 3 1 65 1585.6 305.1 DELTA
1.9.0 watch 5 1 3 1 66 2063.6 278.3 DELTA
```
