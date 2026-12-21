import React, {useEffect, useRef, useState} from "react";
import {Hidden} from "./views";

const LETTERS = ["A", "B", "C", "D", "E", "F"];

function Glyph({path}) {
  return <svg className="icon" viewBox="0 0 24 24" aria-hidden="true"><path d={path}/></svg>;
}

function Ring({pct, color, children}) {
  return <div className="ring" style={{"--pct": pct, "--c": `var(--${color})`}}><span>{children}</span></div>;
}

function gradeRange(grades) {
  if (!grades.length) return "";
  return grades.length === 1 ? `Grade ${grades[0]}` : `Grades ${grades[0]} to ${grades[grades.length - 1]}`;
}

function SubjectCard({card, startPath, token}) {
  const [ready, setReady] = useState(false);
  const canStart = card.action === "start" || card.action === "retake";
  return <section className={"subject-card tint-" + card.color}>
    <div className="subject-top">
      <span className="tile-icon"><Glyph path={card.icon}/></span>
      <span className={"chip chip-" + card.statusKind}>{card.status}</span>
    </div>
    <h3>{card.subject}</h3>
    {card.total != null
      ? <div className="subject-score"><Ring pct={card.pct} color={card.color}><b>{card.pct}%</b><small>{card.score}/{card.total}</small></Ring></div>
      : <p className="muted">{card.available} questions ready for your grade</p>}
    {canStart && !ready && <button type="button" className="btn-big" disabled={!card.available}
      onClick={() => setReady(true)}>{card.action === "retake" ? "Take it again" : "Start test"}</button>}
    {canStart && ready && <form className="ready" action={startPath} method="post" encType="multipart/form-data">
      <Hidden name="csrf_token" value={token}/><Hidden name="subject" value={card.subject}/>
      <p><b>Ready?</b> The timer starts as soon as you begin.</p>
      <div className="actions">
        <button type="submit" className="btn-big">Begin now</button>
        <button type="button" className="secondary" onClick={() => setReady(false)}>Not yet</button>
      </div>
    </form>}
    {card.action === "resume" && <a className="btn btn-big" href={card.href}>Continue test</a>}
    {card.action === "view" && <a className="btn" href={card.href}>See my result</a>}
  </section>;
}

export function TutorHome({grade, grades, minutes, questions, subjects, startPath, token}) {
  return <>
    <section className="hello tint-grape">
      <div className="avatar">{grade}</div>
      <div>
        <h1>Basic Tutor Test</h1>
        <p>Show how well you know the basics you will teach your juniors.</p>
      </div>
      <p className="hello-line">You are in Grade {grade}, so your questions come from {gradeRange(grades)}.</p>
    </section>
    <section className="dash-card tint-grape test-how">
      <div className="facts">
        <span><b>{minutes}</b> minutes</span>
        <span><b>{questions}</b> questions</span>
        <span><b>1</b> subject at a time</span>
      </div>
      <ol className="steps">
        {["Pick a subject", "Computer test", "Oral check", "Result"].map((step, i) =>
          <li key={step} className={i === 0 ? "now" : ""}><span>{i + 1}</span>{step}</li>)}
      </ol>
      <p className="note">Your answers save as you go. If the computer restarts, log in again and press Continue test.
        After the computer test, the Student Support Secretary asks you a few questions in person.</p>
    </section>
    <h2>Pick a subject</h2>
    <div className="subject-grid">{subjects.map(card =>
      <SubjectCard key={card.subject} card={card} startPath={startPath} token={token}/>)}</div>
  </>;
}

function clock(seconds) {
  const s = Math.max(0, seconds);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

export function TutorTest({subject, grade, attemptId, questions, answers: saved, secondsLeft, savePath, submitPath, token,
  preview, back, again}) {
  const storeKey = "tutor-test-" + attemptId;
  const [done, setDone] = useState(false);
  const [answers, setAnswers] = useState(() => {
    if (preview) return {};
    let local = {};
    try { local = JSON.parse(localStorage.getItem(storeKey) || "{}"); } catch (e) { local = {}; }
    return {...saved, ...local};
  });
  const [at, setAt] = useState(0);
  const [endAt] = useState(() => Date.now() + secondsLeft * 1000);
  const [left, setLeft] = useState(secondsLeft);
  const [saveState, setSaveState] = useState("saved");
  const [confirming, setConfirming] = useState(false);
  const formRef = useRef(null);
  const submitting = useRef(false);

  function submit() {
    if (submitting.current) return;
    submitting.current = true;
    if (preview) { setDone(true); setConfirming(false); setAt(0); window.scrollTo(0, 0); return; }
    const form = formRef.current;
    if (form.requestSubmit) form.requestSubmit(); else form.submit();
  }

  useEffect(() => {
    const timer = setInterval(() => {
      const remaining = Math.round((endAt - Date.now()) / 1000);
      setLeft(remaining);
      if (remaining <= 0 || submitting.current) { clearInterval(timer); submit(); }
    }, 500);
    return () => clearInterval(timer);
  }, [endAt]);

  useEffect(() => {
    if (preview) return undefined;
    const warn = event => { if (!submitting.current) { event.preventDefault(); event.returnValue = ""; } };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, []);

  useEffect(() => {
    if (preview) return undefined;
    try { localStorage.setItem(storeKey, JSON.stringify(answers)); } catch (e) { /* storage full or blocked */ }
    setSaveState("saving");
    const timer = setTimeout(async () => {
      try {
        const response = await fetch(savePath, {method: "POST", headers: {"Content-Type": "application/json"},
          body: JSON.stringify({csrf_token: token, answers})});
        const data = await response.json();
        if (data.closed) { submit(); return; }
        setSaveState(response.ok ? "saved" : "offline");
      } catch (e) {
        setSaveState("offline");
      }
    }, 700);
    return () => clearTimeout(timer);
  }, [answers]);

  const q = questions[at];
  const answered = questions.filter(item => answers[item.id] != null).length;
  const unanswered = questions.length - answered;
  const urgent = left <= 300;

  const score = questions.filter(item => answers[item.id] === item.answer).length;

  function choose(index) {
    if (done) return;
    setAnswers(current => ({...current, [q.id]: index}));
  }

  return <div className="test-wrap">
    <div className="test-bar">
      <div><p className="eyebrow">Tutor Test · Grade {grade}</p><strong>{subject}</strong></div>
      <div className="test-progress" aria-label={`${answered} of ${questions.length} answered`}>
        <div className="bar-track"><div style={{width: `${answered / questions.length * 100}%`, background: "var(--leaf)"}}/></div>
        <small>{answered} of {questions.length} answered · {preview ? "preview, nothing is saved"
          : {saved: "saved ✓", saving: "saving…", offline: "not saved, will retry"}[saveState]}</small>
      </div>
      {done
        ? <div className="timer score"><b>{score}/{questions.length}</b><small>correct</small></div>
        : <div className={"timer" + (urgent ? " urgent" : "")} role="timer" aria-live={urgent ? "polite" : "off"}>
          {clock(left)}<small>left</small>
        </div>}
    </div>

    {preview && <div className="note preview-note">
      <p><b>Admin preview.</b> This is exactly what a Grade {grade} student sees. Nothing is recorded{done
        ? ". Correct answers are in green." : ", and the answers show when you finish."}</p>
      <div className="actions">
        <a className="btn secondary" href={again}>New set of questions</a>
        <a className="btn secondary" href={back}>Back to Tutor Test</a>
      </div>
    </div>}

    <section className="dash-card question-card">
      <p className="eyebrow">Question {at + 1} of {questions.length} · {q.topic}{preview ? ` · Grade ${q.grade} concept` : ""}</p>
      <h2 className="question">{q.prompt}</h2>
      <div className="options" role="radiogroup" aria-label="Answers">{q.options.map((option, i) =>
        <button type="button" key={i} role="radio" aria-checked={answers[q.id] === i}
          className={"option" + (answers[q.id] === i ? " picked" : "")
            + (done && i === q.answer ? " right" : done && answers[q.id] === i ? " wrong" : "")} onClick={() => choose(i)}>
          <span className="letter">{LETTERS[i]}</span>{option}
        </button>)}</div>
      <div className="question-nav">
        <button type="button" className="secondary" disabled={at === 0} onClick={() => setAt(at - 1)}>← Back</button>
        {at < questions.length - 1
          ? <button type="button" onClick={() => setAt(at + 1)}>Next →</button>
          : !done && <button type="button" className="btn-big" onClick={() => setConfirming(true)}>Finish test</button>}
      </div>
    </section>

    <section className="dash-card">
      <p className="eyebrow">Jump to a question</p>
      <div className="dots">{questions.map((item, i) =>
        <button type="button" key={item.id} aria-label={`Question ${i + 1}${answers[item.id] != null ? ", answered" : ""}`}
          className={"qdot" + (done ? (answers[item.id] === item.answer ? " done" : " miss")
            : answers[item.id] != null ? " done" : "") + (i === at ? " here" : "")}
          onClick={() => setAt(i)}>{i + 1}</button>)}</div>
      {!confirming && !done && <button type="button" className="secondary finish-early" onClick={() => setConfirming(true)}>Finish test</button>}
      {confirming && <div className="note confirm">
        <p><b>{unanswered ? `You have ${unanswered} question${unanswered > 1 ? "s" : ""} left.` : "All questions answered!"}</b>
          {" "}Once you finish, you cannot change your answers.</p>
        <div className="actions">
          <button type="button" className="btn-big" onClick={submit}>Yes, finish</button>
          <button type="button" className="secondary" onClick={() => setConfirming(false)}>Keep going</button>
        </div>
      </div>}
    </section>

    {!preview && <form ref={formRef} action={submitPath} method="post" encType="multipart/form-data" hidden>
      <Hidden name="csrf_token" value={token}/>
      {Object.entries(answers).map(([id, index]) => <Hidden key={id} name={"q_" + id} value={index}/>)}
    </form>}
  </div>;
}

export function TutorResult(p) {
  const color = p.pct >= 80 ? "leaf" : p.pct >= p.passPercent ? "grape" : p.pct >= 40 ? "sun" : "coral";
  const at = p.decision ? 4 : 2;
  return <>
    {!p.own && <p className="eyebrow">{p.name} · Grade {p.grade}</p>}
    <div className="dash-grid">
      <div className="dash-main">
        <section className={"dash-card initial tint-" + color}>
          <div className="initial-head">
            <div><p className="eyebrow">{p.subject} · computer test</p><h2>{p.own ? "Well done for finishing!" : "Computer test result"}</h2>
              {p.auto && <p>Time ran out, so the test was finished with the answers saved.</p>}</div>
            <span className={"chip chip-" + p.bandKind}>{p.band}</span>
          </div>
          <div className="result-row">
            <Ring pct={p.pct} color={color}><b>{p.pct}%</b><small>{p.score}/{p.total}</small></Ring>
            <div className="bars">{p.byGrade.map(([grade, right, total]) =>
              <div key={grade}>
                <div className="bar-label"><span>Grade {grade} concepts</span><span>{right}/{total}</span></div>
                <div className="bar-track"><div style={{width: `${right / total * 100}%`, background: `var(--${color})`}}/></div>
              </div>)}</div>
          </div>
          <ol className="steps">
            {["Pick a subject", "Computer test", "Oral check", "Result"].map((step, i) =>
              <li key={step} className={i < at ? "done" : i === at ? "now" : ""}><span>{i < at ? "✓" : i + 1}</span>{step}</li>)}
          </ol>
        </section>
      </div>
      <div className="dash-side">
        <section className="dash-card">
          <p className="eyebrow">Oral check</p>
          {p.decision
            ? <><span className={"chip chip-" + p.decisionKind}>{p.decision}</span>
              <ul className="oral-list">{p.oral.map(([text, value]) =>
                <li key={text}><span>{text}</span><b>{value}/5</b></li>)}</ul>
              {p.note && <p className="note">{p.note}</p>}</>
            : <p>{p.own ? "Next, the Student Support Secretary will ask you a few questions in person about these topics."
              : "Not recorded yet."}</p>}
        </section>
        {p.revise.length > 0 && <section className="dash-card">
          <p className="eyebrow">Topics to revise</p>
          <div className="link-row">{p.revise.map(topic => <span key={topic} className="pill-link">{topic}</span>)}</div>
        </section>}
        <a className="btn" href={p.back}>Back to Tutor Test</a>
      </div>
    </div>
  </>;
}
