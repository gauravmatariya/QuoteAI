import React from "react";
import {ArrowUpRight, ArrowRight, Check, FileInput, ListChecks, FileCheck2, Keyboard, ShieldCheck, Play} from "lucide-react";
import {Link} from "../lib/router";
import {HomeComparisonCard} from "../components/HomeComparisonCard";
import {Logo} from "../components/Logo";
import {Fastener} from "../components/Fastener";

const steps = [
  {icon:FileInput,title:"Read the enquiry",body:"Paste an email or import a spreadsheet, PDF or scan. Check uncertain quantities against the original."},
  {icon:ListChecks,title:"Verify each part",body:"Compare material, dimensions and thread type. Flag conflicts and ask the buyer about missing details."},
  {icon:FileCheck2,title:"Issue the quote",body:"Apply customer pricing, check margins and route exceptions for approval. Export the final PDF or Excel file."}
];
export const HomePage: React.FC<{onOpenShortcuts:()=>void; availability?:{workspace:boolean; registration:boolean}}> = ({onOpenShortcuts, availability}) => (
  <div className="qa-home">
    <a href="#main-content" className="skip-link">Skip to main content</a>
    <header className="qa-nav"><div className="qa-wrap">
      <Link to="/" aria-label="QuoteAI home"><Logo variant="wordmark" size={35}/></Link>
      <nav aria-label="Primary"><a href="#workflow">Workflow</a><a href="#compare">Part comparison</a><Link to="/estimate">Quote calculator</Link>
      <button onClick={onOpenShortcuts} aria-label="Keyboard shortcuts and help"><Keyboard size={18}/> Shortcuts</button></nav>
      <div>{availability?.workspace!==false && <Link to="/login" className="qa-signin">Sign in</Link>}
      {availability?.registration===false ? <Link to="/estimate" className="qa-btn navy">Try a quote <ArrowUpRight size={16}/></Link> : <Link to="/register" className="qa-btn navy">Get started <ArrowUpRight size={16}/></Link>}</div>
    </div></header>
    <main id="main-content">
      <section className="qa-wrap qa-hero">
        <div className="qa-copy">
          <div className="qa-kicker"><i/>Industrial sales automation</div>
          <h1>From buyer enquiry to <span>verified quote</span></h1>
          <p>Turn emails, PDFs and spreadsheets into itemised quotes. Catch the wrong grade or size before it reaches your buyer.</p>
          <div className="qa-actions">
            <Link to={availability?.workspace===false?"/estimate":"/sample"} className="qa-btn"><Play size={16} fill="currentColor"/> Try sample RFQ</Link>
            {availability?.registration===false ? <a href="#compare" className="qa-btn ghost">Compare grades <ArrowRight size={17}/></a> :
            <Link to="/register" className="qa-btn ghost">Create workspace <ArrowRight size={17}/></Link>}
          </div>
          <small><Check size={16}/> {availability?.workspace===false?"Sample pricing and exports available. Workspaces are offline.":"Explore a sample request for quotation without signing in."}</small>
        </div>
        <a className="qa-drawing" href="#compare" aria-label="Compare bolt grades">
          <div className="qa-sheet"><span>PART INSPECTION</span><span>01 / 01</span></div>
          <Fastener/>
          <div className="qa-spec"><div><small>DIN 933</small><strong>Hex bolt · M8 × 40</strong></div><span><ShieldCheck size={17}/> SS 316</span></div>
        </a>
      </section>
      <section className="qa-process" id="workflow"><div className="qa-wrap">{steps.map(({icon:Icon,title,body},i)=>
        <article key={title}><div><Icon size={23}/><span>0{i+1}</span></div><h2>{title}</h2><p>{body}</p></article>)}</div></section>
      <section className="qa-wrap qa-compare" id="compare">
        <div><div className="qa-kicker"><i/>Interactive example</div><h2>Same size.<br/>Different steel.</h2>
        <p>The buyer specified SS 316. Both bolts fit, but only one meets the material requirement. Switch between the two grades to see what changes.</p>
        <Link className="qa-btn navy" to="/estimate">Calculate a sample quote <ArrowUpRight size={17}/></Link></div>
        <HomeComparisonCard/>
      </section>
    </main>
    <footer className="qa-wrap"><Logo variant="wordmark" size={27}/><a href="#main-content">Back to top ↑</a></footer>
  </div>
);
