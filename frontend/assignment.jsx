import React, {useEffect, useState} from "react";
<<<<<<< HEAD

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
=======
import {PortalForm} from "./views";

function Select({label, name, choices, value, onChange, required = true}) {
  return <label>{label}<select name={name} value={value} required={required}
    onChange={onChange && (event => onChange(event.target.value))}>
    {choices.map(([id, text]) => <option key={id} value={id}>{text}</option>)}
  </select></label>;
}

const choices = values => values.map(value => [value, value]);
const memberLabels = {mentor: "Student Mentor", analyst: "Academic Analyst", curator: "Content Curator"};

async function load(path, query, signal) {
  const response = await fetch(path + "?" + query, {signal});
  if (!response.ok) throw new Error("Could not load assignment options.");
  return response.json();
}

export function Assignment({path, role, grades, submit, token, sections = [], slots = [],
  venues = [], today = "", requests = []}) {
  const [grade, setGrade] = useState(String(grades[0]));
  const [section, setSection] = useState(sections[0]);
  const [venue, setVenue] = useState(grades[0] + "th " + sections[0]);
  const [date, setDate] = useState(today);
  const [requestId, setRequestId] = useState("");
  const [topic, setTopic] = useState("");
  const [attendees, setAttendees] = useState("");
  const [subject, setSubject] = useState("");
  const [chapter, setChapter] = useState("");
  const [conceptIds, setConceptIds] = useState([]);
  const [result, setResult] = useState(null);
  const curator = role === "curator";
  const query = new URLSearchParams({grade, date}).toString();
  const current = result?.query === query ? result : null;

  useEffect(() => {
    const controller = new AbortController();
    const {signal} = controller;
    Promise.all([
      load("/candidates/" + role, query, signal),
      curator ? load("/council/curriculum/options", query, signal) : [],
    ]).then(([people, catalog]) => {
      if (signal.aborted) return;
      setResult({query, people, catalog});
      if (curator) {
        setSubject(catalog[0]?.subject || "");
        setChapter(catalog[0]?.chapter_id || "");
        setConceptIds([]);
      }
    }).catch(() => {
      if (!signal.aborted) setResult({query, people: [], catalog: [], error: true});
    });
    return () => controller.abort();
  }, [role, query, curator]);

  const catalog = current?.catalog || [];
  const subjects = [...new Set(catalog.map(row => row.subject))];
  const chapters = [...new Map(catalog.filter(row => row.subject === subject)
    .map(row => [row.chapter_id, row.chapter_title]))];
  const concepts = catalog.filter(row => row.chapter_id === chapter && row.concept_id);
  const people = (current?.people || []).map(person => {
    const workload = {mentor: " sessions that week", curator: " pending tasks"}[role];
    return [person.person_id, person.full_name + " — " + person.grade + "th " + person.section +
      (workload ? " (" + person.workload + workload + ")" : "")];
  });
  const emptyMember = current?.error ? "Could not load members" : current ? "No eligible members" : "Loading members…";

  function chooseRequest(id) {
    setRequestId(id);
    const request = requests.find(item => item.id === id);
    if (!request) return;
    setGrade(String(request.grade));
    setSection(request.section);
    setSubject(request.subject);
    setTopic(request.topic);
    setAttendees(request.attendees);
  }

  return <PortalForm {...{path, token, submit}}>
    {role === "mentor" && <Select label="Submitted Request" name="request_id" value={requestId}
      choices={[["", "Independent session"], ...requests.map(item =>
        [item.id, "Grade " + item.grade + " · " + item.subject + " · " + item.topic])]}
      onChange={chooseRequest} required={false}/>}
    <Select label="Grade" name="grade" choices={choices(grades)} value={grade} onChange={value => {
      setGrade(value);
      if (role === "analyst") setVenue(value + "th " + section);
    }}/>
    {curator ? <>
      <Select label="Subject" name="subject" choices={choices(subjects)} value={subject}
        onChange={value => {
          setSubject(value);
          setChapter(catalog.find(row => row.subject === value)?.chapter_id || "");
          setConceptIds([]);
        }}/>
      <Select label="Chapter" name="chapter" choices={chapters} value={chapter}
        onChange={value => { setChapter(value); setConceptIds([]); }}/>
      <fieldset><legend>Subtopic / Concept</legend>
        <label><input type="checkbox" checked={concepts.length > 0 && conceptIds.length === concepts.length}
          disabled={!concepts.length}
          onChange={event => setConceptIds(event.target.checked ? concepts.map(row => row.concept_id) : [])}/> Select All</label>
        <div>{concepts.map(row => <label key={row.concept_id}>
          <input type="checkbox" name="concept_ids" value={row.concept_id} checked={conceptIds.includes(row.concept_id)}
            onChange={event => setConceptIds(event.target.checked
              ? [...conceptIds, row.concept_id] : conceptIds.filter(id => id !== row.concept_id))}/>
          {row.concept_title}
        </label>)}</div>
      </fieldset>
    </> : <>
      <Select label="Section" name="section" choices={choices(sections)} value={section} onChange={value => {
        setSection(value);
        if (role === "analyst") setVenue(grade + "th " + value);
      }}/>
      <label>Subject<input name="subject" value={subject} onChange={event => setSubject(event.target.value)} required/></label>
      <label>Date<input type="date" name="date" value={date} onChange={event => setDate(event.target.value)} required/></label>
      <Select label="Period" name="slot" choices={choices(slots)}/>
      {role === "analyst"
        ? <Select label="Venue" name="venue" choices={choices(venues)} value={venue} onChange={setVenue}/>
        : <Select label="Venue" name="venue" choices={choices(venues)}/>}
    </>}
    <Select key={query + Boolean(people.length)} label={memberLabels[role]} name={role} choices={people.length ? people : [["", emptyMember]]}/>
    {curator && <label>Deadline<input name="deadline" type="date" required/></label>}
    {role === "mentor" && <>
      <label>Chapter<input name="chapter" required/></label>
      <label>Topic<input name="topic" value={topic} onChange={event => setTopic(event.target.value)} required/></label>
      <label>Attendee Names<input name="attendees" value={attendees} onChange={event => setAttendees(event.target.value)}/></label>
    </>}
  </PortalForm>;
>>>>>>> 24d81ef6a9def522f30f8669fd1e7e87b43eea20d02aa8f8837bcab6c8861577
}
