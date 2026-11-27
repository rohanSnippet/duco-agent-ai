import { useState } from "react";
import Markdown from "react-markdown";
import gfm from "remark-gfm";
import { z } from "zod";
import type { ComponentType } from "react";


const title = z.string().min(1).max(300);
const body = z.string().min(1).max(10000);
const prose = z.object({title, content: body});
const choices = z.object({title, options: z.array(title).min(2).max(12), allow_custom: z.boolean()});
const facts = z.object({title, rows: z.array(z.object({label:title, value:body})).min(1)});
const upload = prose.extend({documents:z.array(title).min(1)});
export type Reply = {question:string; values:string[]; component:string; turn:number; index:number};
type Feedback = (answer:Reply, files?:File[]) => void;
type Props<T> = {data:T; disabled:boolean; answer:(values:string[], files?:File[])=>void};
type View = (props:{raw:unknown; disabled:boolean; answer:Props<unknown>["answer"]})=>React.ReactNode;

function register<T>(schema:z.ZodType<T>, Component:ComponentType<Props<T>>):View {
  return ({raw, ...props}) => {
    const parsed = schema.safeParse(raw);
    return parsed.success ? <Component data={parsed.data} {...props}/> : <Fallback/>;
  };
}
function Fallback(){return <p role="status">This part of the response could not be displayed. Ask the agent to restate it.</p>;}
export function Formatted({text}:{text:string}){
  return <div className="rich-text"><Markdown remarkPlugins={[gfm]} skipHtml components={{
    img:()=>null, a:({children})=><span>{children}</span>,
    table:({children})=><div className="table-scroll" tabIndex={0}><table>{children}</table></div>
  }}>{text}</Markdown></div>;
}
function Prose({data}:Props<z.infer<typeof prose>>){return <><h3>{data.title}</h3><Formatted text={data.content}/></>;}
function Rows({data}:Props<z.infer<typeof facts>>){return <><h3>{data.title}</h3><dl className="case-rows">{data.rows.map((row,i)=><div key={i}><dt>{row.label}</dt><dd>{row.value}</dd></div>)}</dl></>;}
function Question({data,disabled,answer,multiple=false}:Props<z.infer<typeof choices>>&{multiple?:boolean}){
  const [selected,setSelected]=useState<string[]>([]);
  const [other,setOther]=useState("");
  const values=[...selected,...(other.trim()?[other.trim()]:[])];
  return <fieldset disabled={disabled}><legend>{data.title}</legend>{data.options.map((option,i)=><label key={i} className="case-option">
    <input type={multiple?"checkbox":"radio"} checked={selected.includes(option)} onChange={()=>{setSelected(multiple?(selected.includes(option)?selected.filter(v=>v!==option):[...selected,option]):[option]);if(!multiple)setOther("");}}/>{option}</label>)}
    {data.allow_custom && <input aria-label="Your own answer" placeholder="Your own answer" value={other} onChange={e=>{setOther(e.target.value);if(!multiple)setSelected([]);}}/>}
    <button disabled={!values.length} onClick={()=>answer(values)}>Submit answer</button></fieldset>;
}
function Upload({data,answer,disabled}:Props<z.infer<typeof upload>>){
  return <><Prose data={data} answer={answer} disabled={disabled}/>{data.documents.map((label,i)=><label className="case-upload" key={i}>{label}
    <input disabled={disabled} type="file" multiple accept=".pdf,.txt,.png,.jpg,.jpeg" onChange={e=>{const list=Array.from(e.target.files??[]);if(list.length)answer([label],list);e.target.value="";}}/></label>)}</>;
}
function Report(props:Props<z.infer<typeof prose>>){
  return <><Prose {...props}/><button onClick={()=>{const url=URL.createObjectURL(new Blob([props.data.content],{type:"text/markdown;charset=utf-8"}));const a=document.createElement("a");a.href=url;a.download="claim-review.md";a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}}>Download report</button></>;
}
const registry:Record<string,View>=Object.fromEntries(Object.entries({
  text:register(prose,Prose), information_alert:register(prose,Prose), action_card:register(prose,p=><><Prose {...p}/><button disabled={p.disabled} onClick={()=>p.answer([p.data.content])}>Discuss this step</button></>),
  report_download:register(prose,Report), single_choice:register(choices,Question),
  multiple_choice:register(choices,p=><Question {...p} multiple/>), confirmation:register(choices,Question),
  document_upload:register(upload,Upload), document_preview:register(prose.extend({document_id:title}),Prose),
  document_analysis:register(facts,Rows), claim_summary:register(facts,Rows), policy_comparison:register(facts,Rows),
  cob_result:register(facts.extend({tool_id:title}),Rows), financial_breakdown:register(facts.extend({tool_id:title}),Rows)
}));
export function Cards({items,turn,disabled,onAnswer}:{items:unknown[];turn:number;disabled:boolean;onAnswer:Feedback}){
  return <>{items.map((raw,index)=>{
    const card=z.object({type:z.string(),title:title.optional()}).safeParse(raw);
    if(!card.success || !Object.hasOwn(registry,card.data.type))return <Fallback key={index}/>;
    const View=registry[card.data.type];
    return <section className={"case-card kind-"+card.data.type} key={index}><View raw={raw} disabled={disabled}
      answer={(values,files)=>onAnswer({component:card.data.type,question:card.data.title??"",values,turn,index},files)}/></section>;
  })}</>;
}
