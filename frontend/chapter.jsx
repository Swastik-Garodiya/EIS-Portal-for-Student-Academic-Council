import React from "react";
import {Post} from "./screens";
const base="/council/curriculum";

function Draft({taskPath,item,concepts,token}) {
  return <section className="card"><h2>{item?"Revise returned item":"Draft New Resource Item"}</h2>
    <Post path={taskPath+"/draft"} token={token} submit={item?"Save revision draft":"Save draft item"}>
    {item && <input type="hidden" name="existing_item_id" value={item.id}/>}
    <label>Resource title<input name="title" defaultValue={item?.title} required/></label>
    <fieldset><legend>Relevant concepts</legend>{concepts.length ? concepts.map(([id,name])=>
      <label key={id}><input type="checkbox" name="concept_ids" value={id}/>{name}</label>) : "Chapter-level work (no sub-concepts listed in sheet)."}</fieldset>
    <label>Upload file<input type="file" name="resource_file"/></label><label>Or YouTube URL<input type="url" name="external_url"/></label>
    <label>Notes<input name="notes"/></label></Post></section>;
}

export function Chapter({task,concepts,items,submissions,owner,reviewer,scoring,token}) {
  const path=base+"/tasks/"+task.chapter_task_id;
  const drafts=items.filter(i=>i.status==="draft");
  return <><section className="card"><h1>Grade {task.grade} {task.subject} · {task.chapter_title}</h1>
    <p>{task.book_or_part} · Curator: {task.curator_name} · Review owner: {task.review_owner_name || "Unclaimed"} · {task.status}</p>
    <a href={base}>Academic Resources</a><p>Brief: {task.brief || "Standard chapter coverage"} · Deadline: {task.deadline || "Open"}</p>
    {task.required_coverage_note && <p>Required coverage note: {task.required_coverage_note}</p>}</section>
    {reviewer && <section className="card"><h2>Secretary Review &amp; Chapter Completion</h2>
      {!submissions.length && <p>No submissions yet.</p>}{submissions.map(s=><div key={s.submission_id}>
      Submission #{s.submission_num} ({String(s.submitted_at).slice(0,16)}) · Owner: {s.owner_name || "Unclaimed"}
      {!s.claimed_by_person_id && <Post token={token} path={base+"/submissions/"+s.submission_id+"/claim"} submit="Claim review"/>}</div>)}
      <Post token={token} path={path+"/accept"} submit="Accept chapter completion"/></section>}
    {owner && !!drafts.length && <Post token={token} path={path+"/submit"} submit="Submit for review">{drafts.map(i=>
      <label key={i.id}><input type="checkbox" name="item_ids" value={i.id} defaultChecked/>{i.title} ({i.status})</label>)}</Post>}
    {!items.length && <p>No resource items drafted yet.</p>}
    {items.map(i=>{const itemPath=base+"/items/"+i.id; return <section key={i.id} className="card">
      <h3>{i.title} <span className="badge">{i.status}</span></h3><p>Kind: {i.kind} · Current v{i.current} · Concepts: {i.concepts.join(", ") || "General chapter coverage"}</p>
      {i.links.map(([label,href])=><a key={label} href={href} target="_blank" rel="noopener">{label} </a>)}{i.comment && <p>Latest feedback: {i.comment}</p>}
      <details><summary>Version &amp; review history ({i.versions.length} versions)</summary>
      {i.versions.map(v=><div key={v.id}>v{v.number} ({v.created}) — {v.file} {v.notes}
        {reviewer && <Post token={token} path={base+"/versions/"+v.id+"/delete"} submit={"Delete version "+v.number}/>}</div>)}
      {i.decisions.map(d=><p key={d.decision_id}>v{d.version_num}: {d.decision} by {d.reviewer_name} {d.internal_score && "(Score: "+d.internal_score+"/10)"} — {d.comment}</p>)}</details>
      {reviewer && <Post token={token} path={itemPath+"/delete"} submit={"Delete "+i.title}/>}
      {reviewer && ["submitted","changes_requested"].includes(i.status) && <Post token={token} path={itemPath+"/review"} submit="Save item decision">
        <label>Decision<select name="decision"><option value="approved">Approve item</option><option value="changes_requested">Request specific changes</option><option value="declined">Reject with reason</option></select></label>
        {scoring && <label>Optional 10-point score<input type="number" min="1" max="10" name="internal_score"/></label>}<label>Comments / required changes<textarea name="comment"/></label></Post>}
      {((reviewer && i.status==="approved") || (owner && !["withdrawn","declined"].includes(i.status))) && <Post token={token} path={itemPath+"/withdraw"} submit="Withdraw resource">
        <label>Reason to withdraw resource<input name="reason" required/></label></Post>}
      {owner && i.status==="changes_requested" && <Draft taskPath={path} item={i} concepts={concepts} token={token}/>}</section>;})}
    {owner && <Draft taskPath={path} concepts={concepts} token={token}/>}</>;
}
