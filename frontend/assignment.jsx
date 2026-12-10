import React, {useEffect, useState} from "react";

async function rows(url, signal) {
  const response = await fetch(url, {signal});
  if (!response.ok) throw Error("Could not load assignment options.");
  return response.json();
}

export function Assignment({fields, role}) {
  const [values, setValues] = useState(() => {
    const initial = Object.fromEntries(fields.filter(f=>f.name).map(f =>
      [f.name, String(f.value || f.choices?.[0]?.[0] || "")]));
    if (role === "analyst") initial.venue = initial.grade+"th "+initial.section;
    return initial;
  });
  const [result, setResult] = useState(null);
  const [checked, setChecked] = useState([]);
  const query = new URLSearchParams({grade:values.grade, date:values.date || ""}).toString();
  useEffect(() => {
    const controller = new AbortController();
    Promise.all([rows("/candidates/"+role+"?"+query,controller.signal),
      role === "curator" ? rows("/council/curriculum/options?"+query,controller.signal) : []])
      .then(([people,catalog]) => setResult({query,people,catalog}))
      .catch(() => {if (!controller.signal.aborted) setResult({query,error:true});});
    return () => controller.abort();
  }, [query,role]);
  const data = result?.query === query ? result : null;
  const catalog = data?.catalog || [];
  const subjects = [...new Set(catalog.map(row=>row.subject))];
  const subject = subjects.includes(values.subject) ? values.subject : subjects[0];
  const chapters = new Map(catalog.filter(r=>r.subject === subject).map(r=>[r.chapter_id,r.chapter_title]));
  const chapter = chapters.has(values.chapter) ? values.chapter : chapters.keys().next().value;
  const concepts = catalog.filter(r=>r.chapter_id === chapter && r.concept_id);
  const people = (data?.people || []).map(p=>[p.person_id, p.full_name+" — "+p.grade+"th "+p.section+
    (role==="mentor" ? " ("+p.workload+" sessions that week)" : role==="curator" ? " ("+p.workload+" pending tasks)" : "")]);
  function change(name,value) {
    const next = {...values,[name]:value};
    if(name==="grade" || name==="date") next[role]="";
    if(["grade","subject","chapter"].includes(name)) setChecked([]);
    if(name==="subject") next.chapter="";
    if(name==="grade" && role==="curator") {next.subject=""; next.chapter="";}
    if(name==="request_id") {
      const request = fields.find(f=>f.view==="requests").items.find(r=>r.id===value);
      if(request) Object.assign(next,{grade:String(request.grade),section:request.section,subject:request.subject,topic:request.topic,attendees:request.attendees,[role]:""});
    }
    if(role==="analyst" && ["grade","section"].includes(name)) next.venue=next.grade+"th "+next.section;
    setValues(next);
  }
  return fields.map((f,i)=>{
    if(f.view==="concepts") return <fieldset key={i}><legend>Subtopic / Concept</legend>
      <label><input type="checkbox" checked={!!concepts.length && concepts.every(c=>checked.includes(c.concept_id))}
        onChange={e=>setChecked(e.target.checked ? concepts.map(c=>c.concept_id) : [])}/> Select All</label>
      {concepts.map(c=><label key={c.concept_id}><input type="checkbox" name="concept_ids" value={c.concept_id}
        checked={checked.includes(c.concept_id)} onChange={e=>setChecked(e.target.checked ? [...checked,c.concept_id] : checked.filter(id=>id!==c.concept_id))}/>{c.concept_title}</label>)}</fieldset>;
    const request = f.view==="requests", name=request ? "request_id" : f.name;
    let options=request ? [["","Independent session"],...f.items.map(r=>[r.id,"Grade "+r.grade+" · "+r.subject+" · "+r.topic])] : f.choices;
    let value=values[name] ?? "";
    if(name===role) { options=data?.error ? [["","Could not load members. Select the grade again."]] : people;
      if(!options.some(([id])=>id===value)) value=options[0]?.[0] || ""; }
    if(role==="curator" && name==="subject") {options=subjects.map(s=>[s,s]); value=subject||"";}
    if(role==="curator" && name==="chapter") {options=[...chapters]; value=chapter||"";}
    if(role==="analyst" && name==="venue" && !values.venue) value=values.grade+"th "+values.section;
    const props={name,value,required:f.required,onChange:e=>change(name,e.target.value)};
    return <label key={name}>{request ? "Submitted Request" : f.label}{options
      ? <select {...props}>{options.map(([id,text])=><option key={id} value={id}>{text}</option>)}</select>
      : <input {...props} type={f.kind}/>}</label>;
  });
}
