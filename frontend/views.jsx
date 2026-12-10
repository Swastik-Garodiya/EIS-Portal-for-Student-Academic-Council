import React, {useState} from "react";

export function Field({label, name, kind, choices, value, required}) {
  return <label>{label}{choices === null
    ? <input {...{name, required}} type={kind} defaultValue={value ?? ""}/>
    : <select {...{name, required}} defaultValue={value ?? ""}>
      {choices.map(([id, text]) => <option key={id} value={id}>{text}</option>)}
    </select>}</label>;
}

export function DataTable({headers, rows, render = value => value}) {
  return <div className="scroll"><table><thead><tr>
    {headers.map((header,i) => <th key={i}>{header}</th>)}
  </tr></thead><tbody>{rows.map((row,i) => <tr key={i}>
    {row.map((cell,j) => <td key={j}>{render(cell)}</td>)}
  </tr>)}</tbody></table></div>;
}

export function Panels({items, selected, render}) {
  const [open, setOpen] = useState(selected);
  const [visited, setVisited] = useState(() => new Set([selected]));
  function toggle(name) {
    setOpen(current => current === name ? "" : name);
    setVisited(previous => previous.has(name) ? previous : new Set(previous).add(name));
  }
  return <><div className="actions">{items.map(([name], i) =>
    <button type="button" key={name} aria-expanded={name === open} aria-controls={"panel" + i}
      onClick={() => toggle(name)}>{name}</button>
  )}</div>{items.map(([name, body], i) =>
    <section key={name} className="card" id={"panel" + i} hidden={name !== open}>
      <h2>{name}</h2>{visited.has(name) && render(body)}</section>
  )}</>;
}

export function Hidden({name, value}) {
  return <input type="hidden" name={name} value={value}/>;
}

export function PortalForm({children, path, token, submit, fields, submitClass, method = "post", ...props}) {
  return <form action={path} method={method} encType={method === "post" ? "multipart/form-data" : undefined} {...props}>
    {token && <Hidden name="csrf_token" value={token}/>}
    {children}<button type="submit" className={submitClass}>{submit}</button>
  </form>;
}

export function PasswordForm({path, token, submit, error}) {
  const [mismatch, setMismatch] = useState(false);

  function matches(form) {
    return form.elements.password.value === form.elements.confirm.value;
  }

  return <PortalForm {...{path, token, submit}}
    onChange={event => {
      const form = event.currentTarget;
      setMismatch(Boolean(form.elements.confirm.value) && !matches(form));
    }}
    onSubmit={event => {
      if (!matches(event.currentTarget)) {
        event.preventDefault();
        setMismatch(true);
        event.currentTarget.elements.confirm.focus();
      }
    }}>
    <label>New Password
      <input type="password" name="password" autoComplete="new-password" minLength={6} required/>
    </label>
    <label>Confirm New Password
      <input type="password" name="confirm" autoComplete="new-password" minLength={6} required
        aria-invalid={mismatch || undefined} aria-describedby={mismatch ? "password-mismatch" : undefined}/>
    </label>
    {mismatch && <p id="password-mismatch" role="alert">Passwords must match.</p>}
    {error && <p role="alert">{error}</p>}
  </PortalForm>;
}

export function DropFile() {
  const input = React.useRef(null);
  const [over, setOver] = useState(false);
  return <label className={over ? "drop over" : "drop"}
    onDragOver={event => { event.preventDefault(); setOver(true); }}
    onDragLeave={() => setOver(false)}
    onDrop={event => {
      event.preventDefault();
      setOver(false);
      if (event.dataTransfer.files.length) input.current.files = event.dataTransfer.files;
    }}>
    Drop your file here<span className="file-button">Upload from Local Device</span>
    <input ref={input} type="file" name="file" accept=".xlsx,.xls,.csv" required/>
  </label>;
}

function CalendarEvent({event, token}) {
  const dialog = React.useRef(null);
  return <>
    <button type="button" className={["event", event.cell, event.status && "event-" + event.status.toLowerCase()].filter(Boolean).join(" ")} onClick={() => dialog.current.showModal()}>
      {event.category && <small className="event-category">{event.category}</small>}
      {event.subject}<small>{event.member}</small>
      {event.status && <small className="event-status">{event.status}</small>}
    </button>
    <dialog ref={dialog}>
      <h2>{event.title}</h2>
      <dl>{event.details.map(([label, value]) =>
        <React.Fragment key={label}><dt>{label}</dt><dd>{value}</dd></React.Fragment>)}</dl>
      {event.complete && <PortalForm path={event.complete} token={token} submit="Mark Session Complete"/>}
      {event.edit && <a href={event.edit}>Edit Session</a>}
      {event.cancel && <PortalForm path={event.cancel} token={token} submit="Cancel Session">
        <Hidden name="version" value={event.version}/>
      </PortalForm>}
      <PortalForm method="dialog" submit="Close"/>
    </dialog>
  </>;
}

export function Calendar({navigation, filters, days, slots, events, token}) {
  const links = items => <div className="actions">
    {items.map(([label, path]) => <a key={label} href={path}>{label}</a>)}
  </div>;
  return <>{links(navigation)}{filters.length > 0 && links(filters)}
    <div className="scroll"><table className="week">
      <thead><tr><th>Period</th>{days.map(([id, name, date]) =>
        <th key={id}>{name}<br/>{date}</th>)}</tr></thead>
      <tbody>{slots.map(slot => <tr key={slot}><th>{slot}</th>{days.map(([id]) =>
        <td key={id}>{(events[id]?.[slot] || []).map(event =>
          <CalendarEvent key={event.id} event={event} token={token}/>)}</td>
      )}</tr>)}</tbody>
    </table></div>
  </>;
}
