# OpenAlex Literature

面向 Codex 的 Linux 文献检索 Skill。可以用关键词、DOI 或 OpenAlex ID 找论文，追踪参考文献与施引论文，维护本地文献库，并导出 Excel、RIS 和 BibTeX。

快速查询使用 OpenAlex。专题研究可并行检索 OpenAlex 和 Semantic Scholar，结合原生相关性排序、语义检索、推荐与双向引文追踪。每页返回后即可阅读。遇到限流时，其他可用来源和缓存可继续工作。

Agent 根据证据缺口、反例与低排名抽查决定何时改词、继续阅读或停止。发现顺序用于安排阅读，相关性、研究质量和研究价值分别记录。

## 安装

以下命令适用于 Linux 新安装，建议使用 Python 3.10 或更高版本。请先安装 Git、Python 的 venv 模块，以及提取 PDF 文本所需的 Poppler（Ubuntu 软件包为 `poppler-utils`）。已有同名 Skill 时，请先备份并检查本地配置。

```bash
skill="$HOME/.agents/skills/openalex-literature"
data="$HOME/.local/share/openalex-literature"
git clone https://github.com/zixuan-go/openalex-literature.git "$skill"
mkdir -p "$data"
python3 -m venv "$data/venv"
"$data/venv/bin/python" -m pip install -r "$skill/requirements.txt"
install -m 700 "$skill/setup-key.sh" "$data/setup-key.sh"
"$data/setup-key.sh"
```

最后一步会在终端隐藏输入，向 OpenAlex 验证密钥，成功后写入 `~/.config/openalex/credentials.env`。如果已经通过环境变量 `OPENALEX_API_KEY` 提供密钥，可以跳过最后一步。不要把密钥写入命令行参数、检索配置或 Git 仓库。

## 使用

在 Codex 中可直接输入「用 $openalex-literature 找 10 篇关于变转速振动预测的论文，列出 DOI、研究对象和实验条件」。也可以运行命令行工具。

```bash
OA="$HOME/.agents/skills/openalex-literature/run"
"$OA" search --query "variable speed vibration prediction" --limit 10
"$OA" search --work W2741809807 --direction citing --limit 5
"$OA" research status
```

默认文献库位于 `~/.local/share/openalex-literature/papers`。可用环境变量 `LITERATURE_HOME` 指定其他绝对路径，或为单次 `research` 命令传入 `--root`。快速检索的缓存单独存放，未建库时 `research status` 会显示 `No catalog yet`。

### 专题检索

以下示例使用旋转机械主题。换主题时请复制配置，按研究问题调整检索方向、年份与查询式。为每次新研究指定唯一的运行名。

```bash
skill="$HOME/.agents/skills/openalex-literature"
OA="$skill/run"
"$OA" research review --config "$skill/references/vibration.json" \
  --run study --mode quick --brief
```

首个成功页面返回后，可在另一个终端用以下命令查看进度和已入库的题录。

```bash
OA="$HOME/.agents/skills/openalex-literature/run"
"$OA" research decide --run study
"$OA" research read --run study --unread
```

检索命令结束后，若有失败或被限流的来源，等冷却期结束再执行 `"$OA" research continue --run study --retry --mode quick --brief`。该命令跳过已成功的检索流。完成研究后，用 `"$OA" research export --run study --xlsx` 生成完整报告和表格。

`research review` 的 `--limit` 控制新增下载量，`search` 的 `--limit` 控制检索返回条数。检索和全文下载可能消耗 API 配额。可选环境变量包括 `SEMANTIC_SCHOLAR_API_KEY` 和 `UNPAYWALL_EMAIL`，后者会向 Unpaywall 提供邮箱。

详见 [Skill 指令](SKILL.md)、[操作指南](references/workflow.md) 和 [文献评价方法](references/appraisal.md)。

## 验证

[验收摘要](VALIDATION.md) 记录了检索时长、覆盖范围和限流情况。安装依赖后，可在仓库根目录运行以下离线测试，验证边检索边阅读、冷却和断点续查。测试使用临时文献库及模拟接口。

```bash
"$HOME/.local/share/openalex-literature/venv/bin/python" -B tests/stream_test.py
```
