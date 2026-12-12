import React from "react";
<<<<<<< HEAD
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
=======
import {Hidden, PortalForm} from "./views";

const base = "/council/curriculum";

function Badge({status}) {
  return <span className="badge">{status}</span>;
}

function ConceptChecks({concepts}) {
  if (!concepts.length) return <span className="muted">Chapter-level work (no sub-concepts listed in sheet).</span>;
  return <div className="checkbox-row">{concepts.map(([id, title]) =>
    <label className="checkbox-item" key={id}><input type="checkbox" name="concept_ids" value={id}/> {title}</label>
  )}</div>;
}

function DraftForm({path, token, concepts, item}) {
  return <PortalForm path={path + "/draft"} token={token} submit={item ? "Save revision draft" : "Save draft item"}
    className={item ? "card" : undefined}
    style={item ? {background: "var(--color-warn-bg)", marginTop: 10} : undefined}>
    {item && <><Hidden name="existing_item_id" value={item.id}/><strong>Revise returned item</strong></>}
    <label>{item ? "Updated title" : "Resource title"}
      <input name="title" defaultValue={item?.title} required/>
    </label>
    {!item && <span>Relevant concepts</span>}
    <ConceptChecks concepts={concepts}/>
    <div className="grid-2">
      <label>{item ? "Upload revised file" : "Upload PDF, worksheet, image or video"}
        <input name="resource_file" type="file"/>
      </label>
      <label>{item ? "Or updated YouTube URL" : "Or YouTube video / Shorts URL"}
        <input name="external_url" type="url"/>
      </label>
    </div>
    <label>{item ? "Revision note" : "Curator notes"}<input name="notes"/></label>
  </PortalForm>;
}

function ItemCard({item, taskPath, concepts, token, canManage, showScore}) {
  const path = base + "/items/" + item.id;
  return <>
    {canManage && <PortalForm path={path + "/delete"} token={token} submit={"Delete " + item.title}/>}
    <div className="card">
      <div className="card-row">
        <div>
          <h3 className="card-title">{item.title} <Badge status={item.status}/></h3>
          <p className="muted">Kind: {item.kind} • Current v{item.version} • Concepts: {item.concepts.join(", ") || "General chapter coverage"}</p>
        </div>
        <div className="actions-inline">{item.links.map(link =>
          <a key={link.label} href={link.path} target={link.newTab ? "_blank" : undefined}
            rel={link.newTab ? "noopener" : undefined} className="btn btn-sm">{link.label}</a>)}</div>
      </div>
      {item.feedback && <p><strong>Latest feedback:</strong> {item.feedback}</p>}
      <details>
        <summary>Version &amp; review history ({item.versions.length} version(s))</summary>
        <ul>{item.versions.map(v =>
          <li key={v.id}>v{v.number} ({v.created}) — {v.source} {v.notes}
            {canManage && <PortalForm path={base + "/versions/" + v.id + "/delete"}
              token={token} submit={"Delete version " + v.number}/>}
          </li>)}</ul>
        <ul>{item.decisions.map(d =>
          <li key={d.id}>v{d.version}: <Badge status={d.decision}/> by {d.reviewer}{" "}
            {d.score ? "(Score: " + d.score + "/10) " : ""}— {d.comment}</li>)}</ul>
      </details>
      {item.canReview && <PortalForm path={path + "/review"} token={token} submit="Save item decision"
        className="card" style={{background: "var(--color-surface-muted)", marginTop: 10}}>
        <div className="actions-inline">
          <label>Decision<select name="decision">
            <option value="approved">Approve item</option>
            <option value="changes_requested">Request specific changes</option>
            <option value="declined">Reject with reason</option>
          </select></label>
          {showScore && <label>Optional 10-point score
            <input name="internal_score" type="number" min="1" max="10" style={{width: 110}}/>
          </label>}
        </div>
        <label>Comments / required changes<textarea name="comment"/></label>
      </PortalForm>}
      {item.canWithdraw && <PortalForm path={path + "/withdraw"} token={token} submit="Withdraw resource"
        className="actions-inline" style={{marginTop: 8}}>
        <input name="reason" type="text" aria-label="Reason to withdraw resource"
          placeholder="Reason to withdraw resource" required style={{minHeight: 36, width: 240}}/>
      </PortalForm>}
      {item.canRevise && <DraftForm path={taskPath} {...{token, concepts, item}}/>}
    </div>
  </>;
}

export function ChapterTask({id, task, token, submissions, items, concepts, canManage, isCurator, showScore}) {
  const path = base + "/tasks/" + id;
  const drafts = items.filter(item => item.status === "draft");
  return <>
    <div className="card">
      <div className="card-row">
        <div>
          <h1>Grade {task.grade} {task.subject} • {task.title}</h1>
          <p className="muted">{task.book} • Curator: {task.curator} • Review owner: {task.owner || "Unclaimed"} • <Badge status={task.status}/></p>
        </div>
        <a href={base} className="btn">Academic Resources</a>
      </div>
      <p><strong>Brief:</strong> {task.brief || "Standard chapter coverage"} • <strong>Deadline:</strong> {task.deadline || "Open"}</p>
      {task.coverage && <p><strong>Required coverage note:</strong> {task.coverage}</p>}
    </div>
    {canManage && <section className="card">
      <h2 className="card-title">Secretary Review &amp; Chapter Completion</h2>
      {submissions.length ? submissions.map(s => <div key={s.id} className="actions-inline" style={{marginBottom: 6}}>
        <span>Submission #{s.number} ({s.submitted}) — Owner: {s.owner || "Unclaimed"}</span>
        {!s.claimed && <PortalForm path={base + "/submissions/" + s.id + "/claim"} token={token}
          submit="Claim review" style={{display: "inline"}}/>}
      </div>) : <p className="muted">No submissions yet.</p>}
      <PortalForm path={path + "/accept"} token={token} submit="Accept chapter completion"/>
    </section>}
    {isCurator && drafts.length > 0 && <PortalForm path={path + "/submit"} token={token} submit="Submit for review"
      className="card banner-info">
      <strong>Submit chapter's ready items for Academic Resources review</strong>
      <div className="checkbox-row" style={{margin: "8px 0"}}>{drafts.map(item =>
        <label key={item.id} className="checkbox-item">
          <input type="checkbox" name="item_ids" value={item.id} defaultChecked/> {item.title} ({item.status})
        </label>
      )}</div>
    </PortalForm>}
    {items.length ? items.map(item => <ItemCard key={item.id} taskPath={path}
      {...{item, concepts, token, canManage, showScore}}/>) :
      <div className="card"><p className="muted">No resource items drafted yet.</p></div>}
    {isCurator && <section className="card">
      <h2 className="card-title">Draft New Resource Item</h2>
      <DraftForm {...{path, token, concepts}}/>
    </section>}
  </>;
>>>>>>> 24d81ef6a9def522f30f8669fd1e7e87b43eea20d02aa8f8837bcab6c8861577
}
