import React, {useEffect, useState} from "react";
import {Hidden, PortalForm} from "./views";

function Select({label, name, choices, value, defaultValue, onChange, required = true}) {
  return <label>{label}<select name={name} value={value} defaultValue={defaultValue} required={required}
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
  venues = [], today = "", requests = [], initial, shared = false}) {
  const [grade, setGrade] = useState(String(initial?.grade ?? grades[0]));
  const [section, setSection] = useState(initial?.section ?? sections[0]);
  const [venue, setVenue] = useState(initial?.venue ?? grades[0] + "th " + sections[0]);
  const [date, setDate] = useState(initial?.date ?? today);
  const [requestId, setRequestId] = useState("");
  const [topic, setTopic] = useState(initial?.topic ?? "");
  const [attendees, setAttendees] = useState(initial?.attendees ?? "");
  const [subject, setSubject] = useState(initial?.subject ?? "");
  const [chapter, setChapter] = useState(initial?.chapter ?? "");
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
    {initial && <Hidden name="version" value={initial.version}/>}
    {shared && <p>This session is part of a series. Changes apply to this meeting’s date, period, venue and mentor.</p>}
    {role === "mentor" && !initial && <Select label="Submitted Request" name="request_id" value={requestId}
      choices={[["", "Independent session"], ...requests.map(item =>
        [item.id, "Grade " + item.grade + " · " + item.subject + " · " + item.topic])]}
      onChange={chooseRequest} required={false}/>}
    {!shared && <Select label="Grade" name="grade" choices={choices(grades)} value={grade} onChange={value => {
      setGrade(value);
      if (role === "analyst") setVenue(value + "th " + section);
    }}/>}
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
      {!shared && <><Select label="Section" name="section" choices={choices(sections)} value={section} onChange={value => {
        setSection(value);
        if (role === "analyst") setVenue(grade + "th " + value);
      }}/>
      <label>Subject<input name="subject" value={subject} onChange={event => setSubject(event.target.value)} required/></label></>}
      <label>Date<input type="date" name="date" value={date} onChange={event => setDate(event.target.value)} required/></label>
      <Select label="Period" name="slot" choices={choices(slots)} defaultValue={initial?.slot}/>
      {role === "analyst"
        ? <Select label="Venue" name="venue" choices={choices(venues)} value={venue} onChange={setVenue}/>
        : <Select label="Venue" name="venue" choices={choices(venues)} defaultValue={initial?.venue}/>}
    </>}
    <Select key={query + Boolean(people.length)} label={memberLabels[role]} name={role} choices={people.length ? (initial && !people.some(([id]) => id === initial.mentor) ? [["", "Choose a mentor"], ...people] : people) : [["", emptyMember]]}
      defaultValue={initial?.mentor}/>
    {curator && <label>Deadline<input name="deadline" type="date" required/></label>}
    {role === "mentor" && !shared && <>
      <label>Chapter<input name="chapter" defaultValue={initial?.chapter} required/></label>
      <label>Topic<input name="topic" value={topic} onChange={event => setTopic(event.target.value)} required/></label>
      <label>Attendee Names<input name="attendees" value={attendees} onChange={event => setAttendees(event.target.value)}/></label>
    </>}
  </PortalForm>;
}
