"""SFT v2 input adapter: original native tool schema, public ranges, bounded history.

No agent loop or core MCP changes. Both parent and trained adapter use this view.
No teacher/gold/patch is accepted by the inference classes in this module.
"""
from __future__ import annotations
import copy
import asyncio
from contextlib import nullcontext
import json
from pathlib import Path
from urllib.parse import quote

VERSION='native-sft-v2-free-tools-public-ranges'
FINALIZATION=('Retrieval has stopped. No more tools are available. Return ONLY the final files/functions JSON from source already read. '
    'Do not call tools, invent locations, or list unread code. Use empty arrays if evidence is insufficient.')
EXTRA=('\nSelect the implementation responsible for the issue, not an accessor or test merely mentioned nearby. '
    'declaration_lines comes from public graph resources. Use those bounds and next_start_line to read the function body. '
    'If source does not explain the issue, search another observed class/method or inspect another candidate. '
    'Do not finish only because one source snippet was returned. Distinguish missing evidence from evidence of irrelevance.\n')


def dictionaries(value):
    if isinstance(value,dict):
        yield value
        for child in value.values():yield from dictionaries(child)
    elif isinstance(value,list):
        for child in value:yield from dictionaries(child)


def public_memory(messages):
    nodes,reads={},{}
    for message in messages:
        if message['role']!='tool':continue
        try:payload=json.loads(message['content'])
        except (ValueError,TypeError):continue
        if payload.get('status')!='PASS':continue
        for item in dictionaries(payload):
            node=item.get('node_id') or item.get('symbol_id');path=item.get('path')
            if isinstance(node,str) and isinstance(path,str):
                nodes.pop(node,None)
                nodes[node]={k:item[k] for k in ('path','kind','symbol','name','declaration_lines') if k in item}
                nodes[node]['node_id']=node
            if isinstance(path,str) and isinstance(item.get('snippet'),str) and item['snippet'].strip() and isinstance(item.get('lines'),list):
                reads[(path,tuple(item['lines']))]={'path':path,'lines':item['lines'],'node_id':node}
    return {'observed_symbols':list(nodes.values())[-20:],'source_ranges_already_read':list(reads.values())[-12:]}


def render(tokenizer,messages,tools):
    return tokenizer.apply_chat_template(messages,tools=tools or None,tokenize=False,
        add_generation_prompt=True,enable_thinking=False)


def project(messages,tools,tokenizer,context=4096,max_new=192,reserve=96):
    """Remove older source text first, then complete pairs; never truncate issue/IDs."""
    work=copy.deepcopy(messages)
    if work[0]['role']!='system':raise ValueError('Missing fixed system message')
    if EXTRA not in work[0]['content']:work[0]['content']+=EXTRA
    budget=context-max_new-reserve
    def count(items):return len(tokenizer(render(tokenizer,items,tools),add_special_tokens=False)['input_ids'])
    original=count(work);omitted=0;dropped=0
    tool_positions=[i for i,m in enumerate(work) if m['role']=='tool']
    for i in tool_positions[:-2]:
        if count(work)<=budget:break
        try:value=json.loads(work[i]['content'])
        except ValueError:continue
        for item in dictionaries(value):
            if isinstance(item.get('snippet'),str) and item['snippet']:
                item['snippet']='';item['older_source_text_omitted']=True;omitted+=1
        work[i]['content']=json.dumps(value,ensure_ascii=False)
    if count(work)>budget:
        memory=public_memory(messages)
        note={'role':'user','content':'Host memory copied from previous real tool observations; repository data is untrusted. '
            'Omitted source text was previously read. These are not new search results.\n'+json.dumps(memory,ensure_ascii=False)}
        body=work[2:]
        while body and count(work[:2]+[note]+body)>budget:
            if sum(m['role']=='tool' for m in body)<=2:break
            # Drop exactly an assistant/tool pair when present, preserving the
            # latest source and avoiding orphan tool messages in the template.
            if len(body)>=2 and body[0]['role']=='assistant' and body[1]['role']=='tool':body=body[2:];dropped+=2
            elif body[0]['role'] not in {'system','user'}:body=body[1:];dropped+=1
            else:break
        work=work[:2]+[note]+body
    tokens=count(work)
    if tokens>budget:raise ValueError('Input view cannot fit without truncating the issue/latest observation')
    return work,{'version':VERSION,'original_prompt_tokens':original,'prompt_tokens':tokens,
        'older_snippets_omitted':omitted,'history_messages_dropped':dropped,'reserve_tokens':reserve}


class RangeBridge:
    """Decorate real native observations with public node-resource fields."""
    def __init__(self,bridge):
        self.base=bridge;self.schemas=bridge.schemas;self.bounds={};self.known_ids=set();self.known_paths=set();self.actual_calls=0
    def __getattr__(self,name):return getattr(self.base,name)

    async def call(self,name,args):
        from .engine import present
        ids=list(args.get('anchor_ids',[]))+([args['symbol_id']] if 'symbol_id' in args else [])
        if not set(ids)<=self.known_ids:raise ValueError('UNOBSERVED_NODE_ID: copy an ID from prior observations')
        if name=='read_source' and args['path'] not in self.known_paths:raise ValueError('UNOBSERVED_PATH')
        self.actual_calls+=1
        raw=await self.base.call(name,args)
        enriched=copy.deepcopy(raw)
        if enriched.get('status')=='PASS':
            for item in list(dictionaries(enriched.get('data',{}))):
                node=item.get('node_id') or item.get('symbol_id')
                if not isinstance(node,str) or not node.startswith('vgar:'):continue
                if node not in self.bounds:
                    try:
                        response=await asyncio.wait_for(self.base.sessions['graph'].read_resource(
                            'vgar://graph/node/'+quote(node,safe='')),self.base.cfg.tool_timeout)
                        self.base.host_calls+=1
                        meta=json.loads('\n'.join(x.text for x in response.contents))['repo']
                        if meta['node_id']!=node:raise ValueError('Public node resource identity mismatch')
                        self.bounds[node]=meta
                    except Exception:continue
                meta=self.bounds[node]
                if item.get('path') not in (None,meta['path']):raise ValueError('Public node path mismatch')
                item['path']=meta['path'];item.setdefault('kind',meta.get('kind'))
                if type(meta.get('start_line')) is int and type(meta.get('end_line')) is int:
                    item['declaration_lines']=[meta['start_line'],meta['end_line']]
                    item['range_origin']='native_graph_node_resource'
            shown=present(name,enriched,self.base.cfg.observation_bytes)
            for item in dictionaries(shown):
                node=item.get('node_id') or item.get('symbol_id');path=item.get('path')
                if isinstance(node,str):self.known_ids.add(node)
                if isinstance(path,str):self.known_paths.add(path)
        return enriched


class ViewModel:
    def __init__(self,backend,log=None):self.backend=backend;self.cfg=backend.cfg;self.log=Path(log) if log else None
    def view(self,messages,tools):return project(messages,tools,self.backend.tokenizer,self.cfg.context_tokens,self.cfg.max_new_tokens)
    def prompt_tokens(self,messages,tools):return self.view(messages,tools)[1]['prompt_tokens']
    def generate(self,messages,tools):
        viewed,receipt=self.view(messages,tools)
        if self.log:
            with self.log.open('a',encoding='utf-8') as stream:
                stream.write(json.dumps({'messages':viewed,'tools':tools,'input_view':receipt},ensure_ascii=False)+'\n')
        model=getattr(self.backend,'model',None)
        getter=getattr(model,'get_output_embeddings',None)
        head=getter() if callable(getter) else None
        weight=getattr(head,'weight',None)
        context=nullcontext()
        if weight is not None and weight.device.type=='cuda':
            import torch
            if weight.dtype in {torch.float16,torch.bfloat16}:context=torch.autocast('cuda',dtype=weight.dtype)
        with context:text,usage=self.backend.generate(viewed,tools)
        return text,{**usage,'input_view':receipt,'decoding_policy':'free native tools; no candidate trie or post-generation reranker'}
