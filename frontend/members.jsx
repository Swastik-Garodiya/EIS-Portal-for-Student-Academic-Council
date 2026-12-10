import React, {useRef, useState} from "react";
import {Hidden, PortalForm} from "./views";

function matchRank(member, query) {
  const fields = [member.sr, member.name, member.email, member.role].map(value => value.toLowerCase());
  if (fields[0].startsWith(query)) return 0;
  if (fields.some(value => value.startsWith(query))) return 1;
  return fields.some(value => value.includes(query)) ? 2 : 3;
}

export function MemberSearch({members, mode, query}) {
  const [text, setText] = useState(query);
  const [focused, setFocused] = useState(false);
  const term = text.trim().toLowerCase();
  const suggestions = term ? members.map(member => ({member, rank: matchRank(member, term)}))
    .filter(item => item.rank < 3).sort((a, b) => a.rank - b.rank).map(item => item.member) : [];
  function list(rows, className) {
    return <ul className={className}>{rows.map(member => <li key={member.id}>
      <a href={"/members?" + new URLSearchParams({panel: mode, member: member.id})}>
        <strong>{member.name}</strong><span>{member.staff ? "Staff · " + member.role : [member.sr, member.role, member.grade + " " + member.section].join(" · ")}</span>
      </a>
    </li>)}</ul>;
  }
  return <div className="member-search" onFocus={() => setFocused(true)}
    onBlur={event => { if (!event.currentTarget.contains(event.relatedTarget)) setFocused(false); }}
    onKeyDown={event => { if (event.key === "Escape") setFocused(false); }}>
    <label>Search by SR Number, User ID, Full Name or Post
      <input type="search" autoComplete="off" value={text}
        onChange={event => { setText(event.target.value); setFocused(true); }}/>
    </label>
    {focused && term && <div className="member-suggestions" aria-label="Suggested members">
      {suggestions.length ? list(suggestions, "member-results") : <p role="status">No matching members.</p>}
    </div>}
    {members.length ? list(members, "member-results member-directory") : <p>No council members found.</p>}
  </div>;
}

export function MemberStatus({active}) {
  return <span className={"member-status " + (active ? "is-active" : "is-inactive")}>
    {active ? "Active" : "Inactive"}
  </span>;
}

export function MemberDelete({member, roles, token, canDelete}) {
  const dialog = useRef(null);
  const details = [
    ["Full Name", member.name], ["User ID", member.email], ["Council Posts", roles.join(", ")],
    ...(member.staff ? [] : [["SR Number", member.sr], ["Class & Section", member.grade + " " + member.section]]),
  ];
  return <section className="card">
    <h3>{member.name}</h3>
    <dl>{details.map(([label, value]) => <React.Fragment key={label}><dt>{label}</dt><dd>{value}</dd></React.Fragment>)}
      <dt>Status</dt><dd><MemberStatus active={member.active}/></dd>
    </dl>
    {canDelete ? <button type="button" className="danger-button"
      onClick={() => dialog.current.showModal()}>Delete Member Details</button>
      : <p>Another council admin must remove your account.</p>}
    <dialog ref={dialog} className="delete-dialog" aria-labelledby="delete-member-title">
      <h3 id="delete-member-title">Are you sure you want to delete this member?</h3>
      <p>{member.name} will be removed from the council and lose portal access.</p>
      <div className="dialog-actions">
        <PortalForm method="dialog" submit="Cancel"/>
        <PortalForm path={"/members/" + member.person + "/delete"} token={token}
          submitClass="danger-button" submit={<><span className="circled-cross" aria-hidden="true">×</span> Delete</>}/>
      </div>
    </dialog>
  </section>;
}


export function MemberForm({member, token, grades, sections, roles}) {
  const [role, setRole] = useState(member?.role_code || "");
  const staff = roles.find(post => post.id === role)?.staff;
  return <PortalForm path="/members" token={token} submit={member ? "Update Member" : "Add Member"}>
    {member && <>
      <Hidden name="person_id" value={member.person_id}/>
      <Hidden name="assignment_id" value={member.assignment_id}/>
    </>}
    <label>Post<select name="role" value={role} onChange={event => setRole(event.target.value)} required>
      <option value="">Choose a post</option>
      {roles.map(post => <option key={post.id} value={post.id}>{post.label}</option>)}
    </select></label>
    <label>Email<input name="user_id" type="email" defaultValue={member?.email} required/></label>
    {!staff && <>
      <label>SR Number<input name="sr_no" defaultValue={member?.sr_number} required/></label>
      <label>Full Name<input name="name" defaultValue={member?.full_name} required/></label>
      <label>Grade<select name="grade" defaultValue={member?.grade ?? ""} required>
        <option value="">Choose a grade</option>
        {grades.map(grade => <option key={grade}>{grade}</option>)}
      </select></label>
      <label>Section<select name="section" defaultValue={member?.section ?? ""} required>
        <option value="">Choose a section</option>
        {sections.map(section => <option key={section}>{section}</option>)}
      </select></label>
    </>}
    <label>{member ? "Reset Password (optional)" : "Initial Password"}
      <input name="password" type="password" autoComplete="new-password" minLength={6} required={!member}/>
    </label>
  </PortalForm>;
}
