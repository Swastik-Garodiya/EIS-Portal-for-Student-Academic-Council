import React,{useRef,useState} from "react";
import {DataTable,Field,Panels} from "./views";

export function Post({path,token,submit,children}) {
  return <form method="post" encType="multipart/form-data" action={path}>{token && <input type="hidden" name="csrf_token" value={token}/>}
    {children}<button>{submit}</button></form>;
}

export function Upload() {
  const input=useRef(null), [over,setOver]=useState(false);
  return <label className={"drop"+(over?" over":"")} onDragOver={e=>{e.preventDefault();setOver(true);}}
    onDragLeave={()=>setOver(false)} onDrop={e=>{e.preventDefault();setOver(false);input.current.files=e.dataTransfer.files;}}>
    Drop your file here<span className="file-button">Upload from Local Device</span>
    <input ref={input} type="file" name="file" accept=".xlsx,.xls,.csv" required/></label>;
}

function CalendarEvent({entry,token}) {
  const dialog=useRef(null);
  return <><button className={"event "+entry.cell} onClick={()=>dialog.current.showModal()}>{entry.subject}<small>{entry.member}</small></button>
    <dialog ref={dialog}><h2>{entry.name}</h2><dl>{entry.details.map(([k,v])=><React.Fragment key={k}><dt>{k}</dt><dd>{v}</dd></React.Fragment>)}</dl>
    {entry.action && <Post path={entry.action} token={token} submit="Mark Session Complete"/>}<form method="dialog"><button>Close</button></form></dialog></>;
}
export function Calendar({days,slots,entries,previous,today,following,selected,filters,token}) {
  const link=(week,cell=selected)=>"?"+new URLSearchParams({week,cell});
  return <><div className="actions"><a href={link(previous)}>← Previous Week</a><a href={link(today)}>Today</a><a href={link(following)}>Next Week →</a></div>
    {!!filters.length && <div className="actions">{filters.map(([cell,name])=><a key={cell} href={link(days[0][0],cell)}>{name}</a>)}</div>}
    <div className="scroll"><table className="week"><thead><tr><th>Period</th>{days.map(([id,label])=><th key={id}>{label}</th>)}</tr></thead>
    <tbody>{slots.map(slot=><tr key={slot}><th>{slot}</th>{days.map(([day])=><td key={day}>{entries.filter(e=>e.day===day && e.slot===slot)
      .map((e,i)=><CalendarEvent key={i} entry={e} token={token}/>)}</td>)}</tr>)}</tbody></table></div></>;
}

export function Members({rows,query,member,roles,grades,sections,token}) {
  function memberForm(row={}) {
    const update=!!row.person_id;
    const fields=[["SR Number","sr_no","text",row.sr_number],["User ID","user_id","email",row.email],["Full Name","name","text",row.full_name],
      ["Post","role","text",row.role_code,Object.entries(roles)],["Grade","grade","text",row.grade,grades.map(v=>[v,v])],
      ["Section","section","text",row.section,sections.map(v=>[v,v])],[update?"Reset Password (optional)":"Initial Password","password","password"]];
    return <Post path="/members" token={token} submit={update?"Update Member":"Add Member"}>{fields.map(([label,name,kind,value,choices=null])=>
      <Field key={name} {...{label,name,kind,value,choices}} required={name!=="password" || !update}/>)}
      {update && ["person_id","assignment_id"].map(k=><input key={k} type="hidden" name={k} value={row[k]}/>)}</Post>;
  }
  const target=rows.find(r=>r.assignment_id===member);
  const update=<><form method="get"><label>Search by SR Number, User ID, Full Name or Post<input name="q" defaultValue={query} required/></label><button>Search</button></form>
    {query && rows.filter(r=>[r.sr_number,r.email,r.full_name,roles[r.role_code]].join(" ").toLowerCase().includes(query.toLowerCase()))
    .map(r=><p key={r.assignment_id}><a href={"?member="+encodeURIComponent(r.assignment_id)}>{r.full_name} · {roles[r.role_code]}</a></p>)}{target && memberForm(target)}</>;
  const teams={class_rep:"Representative Team",mentor:"Student Support",curator:"Academic Resources",analyst:"Research and Insights"};
  const directory=<><h3>Academic Council</h3>{["Core Team",...Object.values(teams)].map(team=><section key={team}><h3>{team}</h3>
    <DataTable headers={["SR Number","Name","Class","Section","User ID","Post"]} rows={rows.filter(r=>(teams[r.role_code]||"Core Team")===team)
      .map(r=>[r.sr_number,r.full_name,r.grade,r.section,r.email,roles[r.role_code]])}/></section>)}</>;
  return <Panels items={[["Add Member",memberForm()],["Update Member",update],["Existing Members",directory]]} selected={query||target?"Update Member":""} render={x=>x}/>;
}
