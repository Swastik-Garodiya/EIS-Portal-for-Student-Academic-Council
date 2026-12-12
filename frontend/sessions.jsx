import React, {useState} from "react";
import {Hidden, PortalForm} from "./views";

export function SessionList({sessions, token}) {
  const [filter, setFilter] = useState("");
  const [menu, setMenu] = useState("");
  const rows = sessions.filter(session => !filter || session.status === filter);
  return <>
    <label className="session-filter">Status
      <select value={filter} onChange={event => {setFilter(event.target.value); setMenu("");}}>
        <option value="">All statuses</option>
        {["Pending", "Cancelled", "Completed"].map(status => <option key={status}>{status}</option>)}
      </select>
    </label>
    {rows.length ? <div className="scroll"><table>
      <thead><tr>{["Date", "Period", "Subject", "Grade & Section", "Mentor", "Venue", "Status", "Actions"]
        .map(title => <th key={title} scope="col">{title}</th>)}</tr></thead>
      <tbody>{rows.map(session => {
        const path = "/council/mentoring/sessions/" + session.id;
        const open = menu === session.id;
        return <tr key={session.id}>
          <td>{session.day}</td><td>{session.slot}</td><td>{session.subject}</td>
          <td>{session.grade} {session.sections}</td><td>{session.mentor}</td><td>{session.venue}</td>
          <td>{session.status}</td><td>{session.status === "Pending" && <>
            <button type="button" className="session-menu-toggle" aria-expanded={open}
              aria-label={"Actions for " + session.subject + " on " + session.day}
              onClick={() => setMenu(open ? "" : session.id)}>⋮</button>
            {open && <div className="session-menu">
              <a href={path + "/edit"}>Edit Session</a>
              <PortalForm path={path + "/cancel"} token={token} submit="Cancel Session">
                <Hidden name="version" value={session.version}/>
              </PortalForm>
            </div>}
          </>}</td>
        </tr>;
      })}</tbody>
    </table></div> : <p>No sessions match this status.</p>}
  </>;
}
