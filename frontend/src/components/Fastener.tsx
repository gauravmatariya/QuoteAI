import React from "react";

// The profile of each thread follows the same pitch down the shank.
export function Fastener({grade="316"}:{grade?:string}) {
  const key=React.useId().replace(/:/g,"");
  const fill=(id:string)=>"url(#"+key+id+")";
  return <svg viewBox="0 0 560 370" aria-hidden="true" className="fastener">
    <defs>
      {[
        ["steel","#3b4962","#8192a9","#fff","#c4cede","#5c6980","#243451","#9baaba"],
        ["ridge","#748398","#ffffff","#ccd8e6","#8ea2ba","#49556d","#253653","#8b98ad"],
        ["edge","#4b5d7b","#fff","#d5dfed","#536687","#e6eff7"],
        ["side","#687994","#374561","#16243f","#64738c"],
        ["cap","#ffffff","#e9eff7","#9babc1","#dfe8f2"]
      ].map(([id,...colors])=><linearGradient key={id} id={key+id} x1="0" x2={id==="cap"?"1":"0"} y1="0" y2="1">{colors.map((c,i)=><stop key={i} offset={i/(colors.length-1)} stopColor={c}/>)}</linearGradient>)}
      <linearGradient id={key+"laser"}><stop stopColor="#4985ff" stopOpacity="0"/><stop offset="1" stopColor="#4b87ff" stopOpacity=".45"/></linearGradient>
    </defs>
    <g className="bolt-float">
      <g transform="rotate(-27 280 185)">
        <path fill={fill("steel")} stroke="#50617b" d="M128 144H465L477 154V216L465 226H128Z"/>
        {Array.from({length:28},(_,i)=><g key={i} transform={"translate("+(161+i*11.15)+" 0)"}>
          <path d="M-6 145L0 139Q14 179 12 222L6 231L1 225Q3 181 -6 145Z" fill={fill("ridge")} stroke="#344055" strokeWidth=".85"/>
          <path d="M0 140Q11 176 10 218" stroke="#edf7ff" opacity=".72" fill="none" strokeWidth="1.6"/>
          <path d="M-5 146L0 141" stroke="white" opacity=".9"/>
        </g>)}
        <path d="M96 106L165 106L199 146V224L165 264H96Z" fill={fill("edge")} stroke="#41506b"/>
        <path d="M129 108H165L197 146L153 146Z" fill={fill("cap")}/>
        <path d="M150 147L199 147V223L150 223Z" fill={fill("steel")}/>
        <path d="M150 224H199L165 264H107Z" fill={fill("side")}/>
        <path d="M59 144L97 106L139 106L168 145V225L139 264H97L59 226Z" fill={fill("edge")} stroke="#495b74"/>
        <path d="M55 147L83 109H128L158 147V223L128 260H83L55 223Z" fill={fill("cap")} stroke="#f8fcff" strokeWidth="2"/>
        <ellipse cx="106" cy="185" rx="48" ry="69" fill={fill("cap")} stroke="#abb9cb" strokeWidth="1.5"/>
        <ellipse cx="106" cy="185" rx="46" ry="67" stroke="#f8fcff" fill="none"/>
        <text transform="translate(106 191) rotate(-90) scale(1 .79)" textAnchor="middle" fill="#64728b" fontFamily="monospace" fontWeight="bold" fontSize="22" letterSpacing="2">SS {grade}</text>
        <g stroke="currentColor" strokeWidth="1" fill="none" opacity=".75">
          <path d="M201 132V89M477 144V89M201 99H477M196 104L206 94M472 104L482 94"/>
          <path d="M484 144H507M484 226H507M499 144V226M494 149L504 139M494 231L504 221"/>
        </g>
        <g fill="currentColor" fontFamily="monospace" fontSize="14" textAnchor="middle"><text x="339" y="88">40 mm</text><text x="520" y="190">M8</text></g>
      </g>
    </g>
    <g className="scan-line"><path fill={fill("laser")} d="M-48 22H0V346H-48Z"/><path d="M0 22V346" stroke="#517eff" strokeWidth="2"/></g>
  </svg>
}
