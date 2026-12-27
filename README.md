# OpenAlex Literature

面向 Codex 的 Linux 文献检索 Skill。可以用关键词、DOI 或 OpenAlex ID 找论文，追踪参考文献与施引论文，维护本地文献库，并导出 Excel、RIS 和 BibTeX。

快速检索使用 OpenAlex。专题综述可以结合 Semantic Scholar、Crossref 和 Unpaywall，筛选候选论文、下载开放全文、提取页码并记录评阅意见。自动排序用于安排阅读顺序，同行评审状态与具体研究结论仍需核对原文。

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

以下示例使用仓库内的旋转机械主题配置，关闭引文扩展和全文下载。换主题时请复制配置，修改项目名、检索词、年份与筛选权重。

```bash
skill="$HOME/.agents/skills/openalex-literature"
"$skill/run" research review --config "$skill/references/vibration.json" \
  --mode quick --rounds 0 --limit 0 --xlsx
```

`research review` 的 `--limit` 控制新增下载量，`search` 的 `--limit` 控制检索返回条数。检索和全文下载可能消耗 API 配额。可选环境变量包括 `SEMANTIC_SCHOLAR_API_KEY` 和 `UNPAYWALL_EMAIL`，后者会向 Unpaywall 提供邮箱。

详见 [Skill 指令](SKILL.md)、[操作指南](references/workflow.md) 和 [文献评价方法](references/appraisal.md)。
