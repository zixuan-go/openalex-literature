"""Linux XLSX fallback. Read the existing exported data, never recompute scores."""
import json
from pathlib import Path
from openpyxl import Workbook
from openpyxl.styles import Font,PatternFill,Alignment
from openpyxl.utils import get_column_letter
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

def save(folder):
    def load(name):return json.loads((folder/(name+'.json')).read_text(encoding='utf8'))
    summary,rows,allrows,rules=map(load,['summary','shortlist','catalog','rubric'])
    book=Workbook()
    book.remove(book.active)
    def sheet(name,head,values):
        sh=book.create_sheet(name)
        sh.freeze_panes='B2'
        sh.sheet_view.showGridLines=False
        sh.append(head.split('|'))
        for row in values:
            cleaned=[]
            for val in row:
                if isinstance(val,(dict,list)):val=json.dumps(val,ensure_ascii=False)
                if isinstance(val,str):
                    val=ILLEGAL_CHARACTERS_RE.sub('',val)
                    if val.lstrip().startswith(('=','+','-','@')):val="'"+val
                cleaned.append(val)
            sh.append(cleaned)
        sh.auto_filter.ref=sh.dimensions
        for col in sh.columns:
            width=min(100,max(16,max(len(str(i.value or '')) for i in col)*1.7))
            sh.column_dimensions[get_column_letter(col[0].column)].width=width
            for cell in col:
                h=cell.row==1
                cell.alignment=Alignment(wrap_text=True,vertical='center')
                cell.font=Font(name='Arial',size=10,bold=h,color='FFFFFF' if h else '153752')
                cell.fill=PatternFill('solid',fgColor='123450' if h else ('EAF5F4' if cell.row%2 else 'FFFFFF'))
                dim=sh.row_dimensions[cell.row]
                dim.height=max(dim.height or 28,min(400,18*(1+int(len(str(cell.value or ''))*1.7/width))))
    def url(p):
        from outputs import url
        return url(p)
    sc=rules['scenarios']
    labels=[s['label'] for s in sc.values()]
    D=rules['dimensions']
    sheet('研究概览','范围|项目|数值',
          [['候选','篇数',len(rows)],['候选','已校验全文',summary['selected_verified']],
           ['候选','待获取',len(rows)-summary['selected_verified']],['候选','可信度已评估',summary['selected_assessed']],
           ['候选','待评估',len(rows)-summary['selected_assessed']],['阅读用途',sc[rules['scenario']]['label'],'空白 Q 代表待评估。未完整复核时仅按可用的 R 和 V 权重归一。']]+
          [['评审',k,v] for k,v in summary['selected_peer'].items()]+
          [['主题',k,v] for k,v in summary['groups'].items()]+
          [['项目',k,v] for k,v in summary.items() if not isinstance(v,(dict,list))])
    sheet('候选文献','阅读顺位|编号|标题|阅读优先分|相关性 R|可信度 Q|科研价值 V|证据等级|评分依据|同行评审|出版类型|本地全文|建议用途|入选原顺位|年份|期刊或会议|原文链接|开放地址|主题|初筛主题分|方法词匹配|问题重合|OpenAlex 引用|Semantic Scholar 引用|高影响力引用|年均引用|命中来源',
          ([i,p['pid'],p['title'],q['priority'],q['R'],q['Q'],q['V'],q['grade'],'全文复核' if q['basis']=='fulltext' else '初筛估计',q['peer'],q['kind'],'已校验' if p['local'] else '待获取',q['route'],q['discovery_position'],p['year'],p['journal'],url(p),p['open_url'],'、'.join(p['tags']),p['relevance'],p['transfer'],p['overlap'],p['citations'],p['s2_citations'],p['influential'],p['annual'],', '.join(p['sources'])] for i,p in enumerate(rows,1) for q in [p['rqv']]))
    sheet('分场景顺位','编号|标题|'+'|'.join([v+s for s in ('顺位','优先分') for v in labels])+'|评分依据',
          ([p['pid'],p['title'],*[p['rqv'][f][k] for f in ('positions','priorities') for k in sc],p['rqv']['basis']] for p in rows))
    sheet('证据核查','编号|标题|评审状态|核查后类型|原始类型|核查说明|来源|等级|原文|署名来源|其他来源|'+'|'.join(a+' '+v[0] for a in D for v in D[a].values()),
          ([p['pid'],p['title'],q['peer'],q['kind'],p['kind'],q['note'],q['source'],q['grade'],url(p),q['publication_check'].get('authors_url'),q['publication_check'].get('sources'),*[q['dimensions'][a].get(k) for a in D for k in D[a]]] for p in rows for q in [p['rqv']]))
    details=[]
    for p in allrows:
        q=p['rqv']
        a=q.get('assessment')
        if not a:continue
        for k,label,score in [('grade_reason',q['grade'],q['Q']),('finding','研究发现',None),('limitations','适用范围与局限',None),('relevance_reason','相关性',q['R']),('value_reason','科研价值',q['V']),('critical_issue','严重问题',None)]:
            if a.get(k):details.append([p['pid'],a['pages'],label,score,a[k],p['title'],a['reviewer'],url(p)])
        for k,v in D['Q'].items():
            details.append([p['pid'],a['pages'],v[0],a['dimensions']['Q'][k],a['evidence'][k],p['title'],a['reviewer'],(k=='independent' and a.get('independent_url')) or url(p)])
        for k,label in rules['checks'].items():details.append([p['pid'],a['pages'],label,None,a['checks'][k],p['title'],a['reviewer'],url(p)])
    if details:sheet('全文评价','编号|物理页|核查项目|分值|评价依据与结论|标题|复核人|来源',details)
    sheet('阅读记录','编号|标题|阅读范围|页码|决定|笔记评分|研究发现|研究关系|来源',
          ([p['pid'],p['title'],*[n.get(k) for k in ('basis','pages','decision','review_score','finding','comparison')],url(p)] for p in allrows for n in p['notes'][-1:]))
    sheet('待获取全文','编号|标题|年份|原文链接|开放地址',([p['pid'],p['title'],p['year'],url(p),p['open_url']] for p in rows if not p['local']))
    sheet('作者与摘要','编号|标题|作者|摘要|来源',([p['pid'],p['title'],'、'.join(p['authors']),p['abstract'],url(p)] for p in rows))
    sheet('版本复核','编号|标题|DOI|核查原因|来源',([p['pid'],p['title'],p['doi'],p['flags']+p['media'],url(p)] for p in allrows if p['flags'] or p['media']))
    from catalog import calls
    sheet('检索与调用','步骤|状态|匹配|返回|检索式或路径|筛选|UTC',([x['name'],x['status'],x.get('matched'),x.get('returned'),d.get('search') or d.get('query') or x['path'],d.get('filter') or d.get('year'),x['time']] for x in calls(folder.parent) for d in [x['params']]))
    sheet('评分规则','用途或维度|R 或分项|Q 或分项权重|V|说明',
          [[v['label'],*v['weights'],'权重为百分数。探索和查新按分数排序，其他用途先分证据组。'] for v in sc.values()]+
          [[a,v[0],v[1],None,rules['signals'].get(k) if a!='Q' else '依据完整复核'] for a in D for k,v in D[a].items()]+
          [[k,None,None,None,v] for k,v in zip('SABCD',['高水平同行评审与独立验证','评审已确认且验证充分','评审已确认，验证有限','查新和方法线索','撤稿或严重问题，排除'])])
    tmp=folder/'Literature.part.xlsx'
    book.save(tmp)
    tmp.replace(folder/'Literature.xlsx')
