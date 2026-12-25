"""教师侧工具。输出只读观察，工程通过、审批及发布均由主审另判。"""
import argparse
import csv
import hashlib
import json
import re
from itertools import combinations
from pathlib import Path
from statistics import mean
from zipfile import ZipFile
from xml.etree import ElementTree as ET

def require(ok, message):
    if not ok:
        raise ValueError(message)

def digest(p):
    with p.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()

def read(p):
    return json.loads(p.read_text(encoding='utf-8-sig'))

def reference(base, item):
    p = (base / item['path']).resolve(strict=True)
    require(p.is_relative_to(base.resolve()) and p.is_file(), '证据越界')
    require(p.stat().st_size and digest(p) == item['sha256'], '证据空白或版本不同')
    return p

def slides(paths):
    """只提取文字供人核查。编号为 XML 部件，逻辑页按 presentation.xml 顺序。"""
    seen = {}
    for p in paths:
        h = digest(p)
        if h in seen:
            seen[h]['copies'].append(p.name)
            continue
        entry = seen[h] = dict(copies=[p.name], pages=[])
        with ZipFile(p) as z:
            def xml(name):
                info = z.getinfo(name)
                require(info.file_size <= 4*1024**2, '超限改人工核页')
                raw = z.read(info)
                require(b'<!DOCTYPE' not in raw.upper(), '不支持 DTD')
                return ET.fromstring(raw)
            rels = {e.attrib['Id']: e.attrib['Target'] for e in xml('ppt/_rels/presentation.xml.rels')}
            ids = xml('ppt/presentation.xml').findall('./{*}sldIdLst/{*}sldId')
            require(0 < len(ids) <= 500, '需分段核页')
            for page, e in enumerate(ids,1):
                rid = next(v for k,v in e.attrib.items() if k.endswith('}id'))
                ref = rels[rid].removeprefix('/ppt/')
                require(re.fullmatch(r'slides/slide[0-9]+\.xml', ref),'核对幻灯片路径')
                tree = xml('ppt/'+ref)
                lines = [''.join(t.text or '' for t in x.iterfind('.//{*}t')) for x in tree.iterfind('.//{*}p')]
                text = ' '.join(s for s in lines if s.strip())
                cues = [k for k in ('进胶','浇口','分型','斜顶','行程','建议','禁止','待确认') if k in text]
                entry['pages'].append(dict(page=page, source=ref, text=text[:1500], cues=cues,
                                           图示及效力='人工复核',截短=len(text)>1500))
    require(seen, '无可读 PPTX，改人工核图')
    return seen

def analogues(cases, query, fields, target):
    """只按设计前可知特征查找，输出冲突及未知项，不表决。"""
    require(fields and set(query)<=set(fields) and target not in fields and 'id' not in fields,'输入含目标或未许可字段')
    selected = {k:v for k,v in query.items() if v not in (None,'','未知')}
    require(selected,'无可比较条件')
    require(cases,'案例为空')
    groups = {}
    for c in cases:
        key = c['id']
        require(key and (key not in groups or groups[key]==c),'同一项目版本冲突')
        groups[key] = c
    matches, different, missing = [],[],[]
    for c in groups.values():
        if any(c.get(k) in (None,'','未知') for k in [*selected,target]):
            missing.append(c['id'])
            continue
        diff = [k for k,v in selected.items() if v != c[k]]
        row = dict(id=c['id'], different=diff, result=c[target])
        (different if diff else matches).append(row)
    return dict(matches=matches, unknown=missing, alternatives=sorted(different,key=lambda v:len(v['different'])),
                conflict=len({r['result'] for r in matches})>1, 自动定型=False)

def prepare(mode):
    steps=[
        ('选型',{'题面与方案': ['题面','选型记录'], '备选与淘汰': ['选型记录','候选比较']}),
        ('局部',{'原位与运动': ['产品','局部几何','动作序列'], '交接及回程': ['动作序列','保持条件']}),
        ('交付前',{'修复点与邻件':['整模','动作序列','复验'], '图模和软件边界':['整模','图纸','分析边界']})]
    require(mode in ('辅导','盲测'),'核实训练模式')
    return dict(mode=mode,steps=[dict(name=n,checks={k:dict(depends=v) for k,v in spec.items()}) for n,spec in steps])

def form(plan):
    policy=read(plan)
    deps={k:dict(path='',sha256='') for s in policy['steps'] for c in s['checks'].values() for k in c['depends']}
    checks={}
    for s in policy['steps']:
        for k,c in s['checks'].items():
            require(k not in checks,'检查项须唯一')
            checks[k]=dict(status='待核',finding='',versions={v:'' for v in c['depends']},
                           evidence=[dict(path='',sha256='',where='')])
            if 'baseline' in c or 'options' in c:checks[k]['choice']=''
            if 'options' in c:
                checks[k].update(basis='',reasons={name:'' for name in c['options']})
    return dict(plan_sha256=digest(plan),hint=None,inputs=deps,checks=checks)

def review(base, plan, report):
    """主审预先冻结检查项和上游版本。只允许程序判断证据完整性。"""
    require(report['plan_sha256']==digest(plan),'检查范围已变')
    policy = read(plan)
    require(policy['mode'] in ('辅导','盲测') and policy['steps'],'缺任务类型或阶段')
    require(type(report['hint']) is bool,'提示记录缺失')
    if policy['mode']=='盲测' and report['hint']:
        return dict(action='转辅导记录，不能计独立',independent=False)
    require(len({x['name'] for x in policy['steps']})==len(policy['steps']), '重复阶段')
    used = set()
    progress = []
    for stage in policy['steps']:
        issues = []
        require(stage['name'] and stage['checks'],'空阶段')
        for key, spec in stage['checks'].items():
            require(key not in used and spec['depends'],'重复项或未列来源')
            used.add(key)
            entry = report['checks'].get(key)
            if not entry:
                issues.append([key,'漏项'])
                continue
            try:
                require(entry['status']=='主审已核' and entry['finding'].strip(),'缺证或有未闭合问题')
                require(set(entry['versions'])==set(spec['depends']),'依赖遗漏')
                for name in spec['depends']:
                    actual = reference(base, report['inputs'][name])
                    require(entry['versions'][name]==digest(actual),'变更后须重验')
                require(entry['evidence'],'缺实证')
                for item in entry['evidence']:
                    reference(base,item)
                    require(item['where'].strip(),'缺证据定位')
                if 'options' in spec:
                    options=spec['options']
                    require(isinstance(options,list) and len(set(options))==len(options)>=2 and
                            all(isinstance(x,str) and x.strip() for x in options),'至少两项不重复候选')
                    require(entry.get('choice') in options and set(entry.get('reasons',{}))==set(options),'缺选择或候选依据')
                    require(len({x.strip() for x in entry['reasons'].values() if x.strip()})==len(options),'缺方案差异或淘汰理由')
                    require(entry.get('basis','').strip(),'缺共同工况')
                    require('baseline' not in spec or spec['baseline'] in options,'缺基准备选')
                if 'baseline' in spec:
                    require(bool(spec['baseline'].strip()) and bool(entry['choice'].strip()),'缺方案')
                    if entry['choice']!=spec['baseline']:
                        require('comparison' in entry and 'approval' in entry, '偏离基准，缺少'+'、'.join(s for k,s in [('comparison','同条件比较'),('approval','批准依据')] if k not in entry))
                        for field in ('comparison','approval'):
                            ref=entry[field]
                            reference(base,ref)
                            require(ref['where'].strip(),'缺同位置比较或变更批准定位')
                        require(entry['approval']['sha256']!=entry['comparison']['sha256'],'批准和同条件对照需分别取证')
                        require(entry['approval']['sha256'] in spec.get('approved',[]),'变更未经确认')
            except (KeyError, ValueError, OSError, TypeError, AttributeError) as exc:
                issues.append([key,str(exc)])
        if issues:
            return dict(action='退回本阶段' if policy['mode']=='辅导' else '教师侧记缺口，禁止提示',
                        stage=stage['name'],issues=issues,completed=progress)
        progress.append(stage['name'])
    require(set(report['checks'])==used,'存在计划外检查项，单独确认')
    return dict(action='清单齐备，仍需独立核验实物与工况',completed=progress)

def experience(instance):
    """记录缺失和已执行未闭合分列，绝不把自报通过当作工程验证。"""
    frozen=instance/'锁定答卷'
    inputs=instance/'input/knowledge/mistakes'
    manifest=read(instance/'封存清单.json')
    registry=read(instance/'输入清单.json')
    expected={p.relative_to(inputs).as_posix():p for p in inputs.glob('*/*.md') if p.parent.name==p.stem}
    report='纠错经验执行记录.csv'
    if report not in manifest:
        return dict(status='无可比记录，历史卷不补填',count=len(expected))
    f=reference(frozen,dict(path=report,sha256=manifest[report]))
    result={}
    with f.open(encoding='utf-8-sig',newline='') as stream:
        for e in csv.DictReader(stream):
            name=e['条目']
            p=expected.pop(name,None)
            require(p is not None,'未知或重复条目')
            proof=e['证据文件']
            state='自报结果待主审实核'
            if digest(p)!=e['正文SHA256'] or registry.get('knowledge/mistakes/'+name)!=digest(p):
                state='条目错版'
            elif e['阅读']!='已读':state='阅读缺证'
            elif e['适用性']!='适用':state='复核排除或待定理由'
            elif e['执行']!='已执行':state='未执行'
            elif proof not in manifest:state='缺锁稿证据'
            else:
                reference(frozen,dict(path=proof,sha256=manifest[proof]))
                if e['结果']!='通过':state='已执行未闭合'
            result[name]=dict(status=state,claimed=e['结果'],proof=proof)
    return dict(rows=result,missing=sorted(expected))

def scores(p):
    rows=[]
    for line in p.read_text(encoding='utf-8-sig').splitlines():
        cols=[x.strip() for x in line.split('|')]
        if len(cols)<5 or cols[0] or not re.match(r'^(?:[①-⑳]|\d+\s)',cols[1]):
            continue
        n=ord(cols[1][0])-ord('①')+1 if '①'<=cols[1][0]<='⑳' else int(cols[1].split()[0])
        require(n==len(rows)+1 and cols[2] in ('0','1','3','5') and cols[3], '核对分项、顺序及证据')
        rows.append(int(cols[2]))
        if len(rows)==20:break
    totals=re.findall(r'(?<!\d)(\d{1,3})\s*/\s*100(?!\d)',p.read_text(encoding='utf-8-sig')[:500])
    require(len(rows)==20 and totals and sum(rows)==int(totals[0]),'V2 分项与总分不符')
    return rows

def local_ref(instance,item):
    require(item.get('where','').strip(), '缺证据定位')
    return reference(instance,item)

def version_id(instance, dispatch, inputs):
    prompt=(instance/'提示词.txt').read_text(encoding='utf-8-sig')
    for name in (str(instance),instance.as_posix()):
        prompt=prompt.replace(name,'{{工作目录}}')
    require(prompt.strip(), '缺实际发题提示')
    record=[inputs,prompt,dispatch['model'],dispatch['reasoning_effort'],dispatch['fork_context']]
    return hashlib.sha256(json.dumps(record,sort_keys=True,ensure_ascii=False).encode()).hexdigest()

def provenance(base,t,main_parts):
    lock=reference(base,t['lock'])
    instance=lock.parent
    require(instance.name==t['id'] and instance.parents[2].name==t['project']
            and instance.parents[1].name=='子代理答卷' and lock.name=='封存清单.json','卷号或项目与封存位置不符')
    review=reference(base,t['review'])
    require(review==instance/'教师评审.md','评审不属于本卷')
    manifest=read(lock)
    require(isinstance(manifest,dict),'封存索引格式错误')
    parts=set()
    for ext in [('.stp',),('.dxf','.dwg')]:
        candidates=[k for k in manifest if len(Path(k).parts)==1 and k.lower().endswith(ext)]
        require(candidates,'缺根目录交付主件，不接受局部件替代')
        for k in candidates:
            reference(instance/'锁定答卷',dict(path=k,sha256=manifest[k]))
            parts.add(manifest[k])
    require(not main_parts.intersection(parts),'重复使用其他答卷主件，需主审核对')
    main_parts.update(parts)
    dispatch_path=instance/'调度核验.json'
    dispatch=read(dispatch_path)
    require(dispatch['agent']==t['agent'] and dispatch['输入']==digest(instance/'输入清单.json'),'代理或输入清单与调度不符')
    inputs=read(instance/'输入清单.json')
    require(inputs and dispatch['提示模板']==inputs.get('skills/mold-design-training/references/assignment.md'),'提示模板与冻结输入不符')
    version=version_id(instance,dispatch,inputs)
    require(t['version'] in (dispatch['输入'],version),'无法复原版本')
    eligible=t.get('isolation')=='VERIFIED' and t.get('hint') is False and t.get('first') is True
    if eligible:
        require(dispatch.get('隔离')=='VERIFIED' and dispatch.get('fork_context') is False,'调度不能证明独立隔离')
        require(t.get('audit'),'缺独立核验凭据')
        path=local_ref(instance,t['audit'])
        require(path==instance/'独立核验.json','独立核验位置有误')
        proof=read(path)
        require(proof['agent']==t['agent'] and proof['version']==version and proof['first'] is True
                and proof['hint'] is False and proof['dispatch']==digest(dispatch_path)
                and proof['lock']==digest(lock) and proof['review']==digest(review),'独立核验未绑定本卷本版')
        for key in ('access','session'):
            local_ref(instance,proof[key])
        require(proof['access']['sha256']!=proof['session']['sha256'],'隔离与会话记录需分开核实')
        access=read(local_ref(instance,proof['access']))
        require(access.get('scope')=='agent' and access.get('agent')==t['agent']
                and access.get('dispatch')==proof['dispatch'] and access.get('session')==proof['session']['sha256'],
                '权限证据未覆盖本次答题代理全部入口')
        checks=access.get('checks',{})
        require(isinstance(checks,dict) and all(checks.get(k)==v for k,v in {
            'input_read':'allowed','input_write':'denied','output_write':'allowed',
            'answer':'denied','prior':'denied','teacher':'denied','unlisted':'denied',
            'memory':'denied','other_tools':'denied'}.items()),'缺正反对照、存在未受限入口或隔离无法确认')
        raw=local_ref(instance,access['evidence'])
        require(raw.is_relative_to(instance) and access['evidence']['sha256'] not in
                (proof['session']['sha256'],proof['access']['sha256']),'缺单独访问实测记录')
        frozen=instance/'input'
        require({f.relative_to(frozen).as_posix() for f in frozen.rglob('*') if f.is_file()}==set(inputs),'输入含漏项或额外内容')
        for k,h in inputs.items():
            reference(frozen,dict(path=k,sha256=h))
        from check_delivery import check
        check(instance/'锁定答卷',frozen)
        require(digest(instance/'锁定答卷/锁稿.json')==manifest.get('锁稿.json'),'锁稿摘要不符')
        rows=read(instance/'锁定答卷/锁稿.json')['files']
        require({row['path']:row['sha256'] for row in rows}=={k:h for k,h in manifest.items() if k!='锁稿.json'},'封存与锁稿有差异')
    return review,version,eligible

def trend(base, cfg):
    rows,excluded,agents,locks=[],[],set(),set()
    main_parts=set()
    all_ids=[t['id'] for t in cfg['trials']]
    require(all(all_ids) and len(all_ids)==len(set(all_ids)),'状态列表含重复卷号或空卷号')
    for t in cfg['trials']:
        require(t.get('state') in ('已评锁稿','未锁','待评','中断','作废'), '未知状态')
        if t.get('state')!='已评锁稿':
            excluded.append(t['id'])
            continue
        require(t['id'] and t['agent'] and t['agent'] not in agents and t['lock']['sha256'] not in locks,'重复答卷或代理')
        require(t['project']==cfg['project'] and t['rubric']==cfg['rubric']=='V2','跨题或跨口径或非 V2')
        require(t['id'] not in [x['id'] for x in rows] and t['version'],'检查卷号或输入版本')
        agents.add(t['agent'])
        review,version,eligible=provenance(base,t,main_parts)
        locks.add(t['lock']['sha256'])
        pts=scores(review)
        rows.append(dict(id=t['id'],pts=pts,total=sum(pts),version=version,eligible=eligible))
    require(rows,'没有已评数据')
    totals=[r['total'] for r in rows]
    deltas=[[b-a for a,b in zip(l['pts'],r['pts'])] for l,r in zip(rows,rows[1:])]
    near=[[l['id'],r['id']] for l,r in combinations(rows,2) if abs(l['total']-r['total'])<=5]
    flat=len(rows)>=3 and max(totals[-3:])==totals[-3]
    versions={}
    for r in rows:
        if r['eligible']:versions.setdefault(r['version'],[]).append(r['id'])
    return dict(rows=rows,excluded=excluded,minimum=min(totals),maximum=max(totals),mean=mean(totals),
                near=near,delta=deltas,review=bool(near or flat),independent_by_version=versions,
                persistent_low=[i for i,col in enumerate(zip(*(r['pts'] for r in rows)),1) if len(col)>=2 and max(col)<=1])

def outcomes(base, cfg):
    """按同一条件拆出适用、未判、首选正确和新失效，缺证时不自动补零。"""
    audited = trend(base,cfg)
    scope = cfg['mechanisms']
    require(scope and len(scope)==len(set(scope)), '能力范围未冻结')
    groups={}
    for version,ids in audited['independent_by_version'].items():
        counters={k:dict(适用=0,未判=0,首选正确=0,首选错=0,排除=0,关键失效卷=[],末版未判=[]) for k in scope}
        for t in cfg['trials']:
            if t['id'] not in ids:continue
            for k in scope:
                item=t.get('observations',{}).get(k)
                row=counters[k]
                if not item:
                    row['未判']+=1
                    row['末版未判'].append(t['id'])
                    continue
                instance=reference(base,t['lock']).parent
                final=local_ref(instance,item['proof'])
                if item['first'] in ('首选正确','首选错'):
                    require(item.get('initial'),'缺首选证据')
                    first=local_ref(instance,item['initial'])
                    require(first.is_relative_to(instance/'锁定答卷') and first!=final
                            and item['initial']['sha256']!=item['proof']['sha256'],'首选须独立留档')
                    rel=first.relative_to(instance/'锁定答卷').as_posix()
                    require(read(instance/'封存清单.json').get(rel)==item['initial']['sha256'],'首选没有封存')
                if item['first']=='排除':
                    require(item.get('why','').strip() and item['final']=='排除','缺排除理由或发生改选')
                    row['排除']+=1
                    continue
                require(item['first'] in ('首选正确','首选错','未判') and item['final'] in ('关键失效','已复核','未判'),'不明判定')
                row['适用']+=1
                row[item['first']]+=1
                if item['final']=='关键失效':row['关键失效卷'].append(t['id'])
                if item['final']=='未判':row['末版未判'].append(t['id'])
        for r in counters.values():
            n=r['首选正确']+r['首选错']
            r['可判数']=n
            r['首选正确率']=r['首选正确']/n if n else None
            r['缺适用性']=len(ids)-r['排除']-r['适用']
            r['末版可判数']=len(ids)-r['排除']-len(r['末版未判'])
            r['末版关键失效率']=len(r['关键失效卷'])/r['末版可判数'] if r['末版可判数'] else None
        totals=[r['total'] for r in audited['rows'] if r['id'] in ids]
        groups[version]=dict(ids=ids,metrics=counters,同版可重复比较=len(ids)>=2,最低分=min(totals),均分=mean(totals))
    return dict(分组=groups,未取得可比独立样本=not any(x['同版可重复比较'] for x in groups.values()),自动发布=False)

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('op',choices=['slides','cases','review','trend','experience','outcomes','prepare','form'])
    ap.add_argument('--base',type=Path)
    ap.add_argument('files',nargs='+',type=Path)
    a=ap.parse_args()
    p=a.files[0].resolve()
    base=a.base or p.parent
    if a.op=='prepare':out=prepare(str(a.files[0]))
    elif a.op=='form':out=form(p)
    elif a.op=='experience':out=experience(p)
    elif a.op=='outcomes':out=outcomes(base,read(p))
    elif a.op=='slides':out=slides(a.files)
    elif a.op=='cases':out=analogues(**read(p))
    elif a.op=='review':out=review(base,p,read(a.files[1]))
    else:out=trend(base,read(p))
    print(json.dumps(out,ensure_ascii=False,indent=2))
