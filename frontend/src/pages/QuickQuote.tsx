import React, {useState} from "react";
import {useQuery} from "@tanstack/react-query";
import {ArrowLeft, Download, FileSpreadsheet, CheckCircle2, AlertTriangle} from "lucide-react";
import {Link} from "../lib/router";
import {apiRequest} from "../lib/api";
import {Logo} from "../components/Logo";
import {Fastener} from "../components/Fastener";

type Estimate = Record<"pieces"|"price"|"gross_subtotal"|"discount_total"|"tax_total"|"grand_total",string>;
const format = (amount:string)=>new Intl.NumberFormat("en-IN",{style:"currency",currency:"INR"}).format(Number(amount));

export const QuickQuote:React.FC<{offline?:boolean}>=({offline})=>{
 const [boxes,setBoxes]=useState(2);
 const [discount,setDiscount]=useState(0);
 const [grade,setGrade]=useState("316");
 const compatible=grade==="316";
 const endpoint="/sample/estimate?boxes="+boxes+"&discount="+discount+"&grade="+grade;
 const result=useQuery({queryKey:["estimate",boxes,discount,grade],queryFn:({signal})=>apiRequest<Estimate>(endpoint,{signal}),enabled:compatible,staleTime:300000});
 const data=result.data;
 return <div className="qa-home qa-lab">
  <header className="qa-nav"><div className="qa-wrap"><Link to="/"><Logo variant="wordmark" size={32}/></Link>
   <Link className="qa-signin" to="/"><ArrowLeft size={15}/> Back to home</Link></div></header>
  <main className="qa-wrap">
   <div className="qa-kicker"><i/>Sample RFQ · 001</div><h1>Build a sample quote</h1>
   <p>{offline?"Workspace services are unavailable. You can still price this sample and download it.":"Test the pricing engine using fictional catalogue data."} Changes here are not saved.</p>
   <div className="qa-lab-grid">
    <section>
     <div className="qa-drawing"><Fastener grade={grade}/></div>
     <h2>Buyer request</h2><p>M8 × 40 mm hex bolts · SS 316 · DIN 933</p>
     <fieldset><legend>Catalogue grade</legend>
     {["304","316"].map(g=><button key={g} className="btn btn-secondary" aria-pressed={grade===g} onClick={()=>setGrade(g)}>SS {g}</button>)}</fieldset>
     <div className={"alert "+(compatible?"alert-confirmed":"alert-conflict")} role="status">
       {compatible?<><CheckCircle2 size={18}/> Grade matches the request.</>:<><AlertTriangle size={18}/> Grade mismatch. Choose SS 316 to continue.</>}
     </div>
    </section>
    <section>
     <h2>Pricing and quantities</h2>
     <label>Boxes of 50 <select className="input" value={boxes} onChange={e=>setBoxes(+e.target.value)}>{Array.from({length:18},(_,i)=><option value={i+1} key={i}>{i+1} · {(i+1)*50} pieces</option>)}</select></label>
     <label>Discount <select className="input" value={discount} onChange={e=>setDiscount(+e.target.value)}>{[0,2,5,7,10].map(n=><option key={n} value={n}>{n}%</option>)}</select></label>
     {!compatible?<p>Pricing paused until the grade matches.</p>:result.isError?<button className="btn btn-secondary" onClick={()=>void result.refetch()}>Retry calculation</button>:!data?<p role="status">Calculating…</p>:<>
      <dl aria-live="polite" key={endpoint}>
      <div><dt>{data.pieces} × {format(data.price)}</dt><dd>{format(data.gross_subtotal)}</dd></div>
      <div><dt>Discount</dt><dd>− {format(data.discount_total)}</dd></div>
      <div><dt>Sample tax (18%)</dt><dd>{format(data.tax_total)}</dd></div>
      <div><dt>Total</dt><dd>{format(data.grand_total)}</dd></div>
      </dl>
      <div className="qa-actions"><a className="qa-btn" href={"/api/v1"+endpoint+"&output=pdf"} download><Download size={17}/> Save PDF</a>
      <a className="qa-btn ghost" href={"/api/v1"+endpoint+"&output=xlsx"} download><FileSpreadsheet size={17}/> Save Excel</a></div>
     </>}
    </section>
   </div>
  </main>
 </div>
}
