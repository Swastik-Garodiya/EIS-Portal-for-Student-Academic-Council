import React, {useState} from "react";

export function Field({label, name, kind, choices, value, required}) {
  return <label>{label}{choices === null
    ? <input {...{name, required}} type={kind} defaultValue={value ?? ""}/>
    : <select {...{name, required}} defaultValue={value ?? ""}>
      {choices.map(([id, text]) => <option key={id} value={id}>{text}</option>)}
    </select>}</label>;
}

export function DataTable({headers, rows}) {
  return <div className="scroll"><table><thead><tr>
    {headers.map((header,i) => <th key={i}>{header}</th>)}
  </tr></thead><tbody>{rows.map((row,i) => <tr key={i}>
    {row.map((cell,j) => <td key={j}>{cell}</td>)}
  </tr>)}</tbody></table></div>;
}

export function Panels({items, selected, render}) {
  const [open, setOpen] = useState(selected);
  return <><div className="actions">{items.map(([name]) =>
    <button type="button" key={name} aria-expanded={name === open}
      onClick={() => setOpen(open === name ? "" : name)}>{name}</button>
  )}</div>{items.map(([name, body], i) =>
    <section key={name} className="card" id={"panel"+i} hidden={name !== open}>
      <h2>{name}</h2>{render(body)}</section>
  )}</>;
}
