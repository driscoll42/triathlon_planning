"""Self-contained styles for the local, script-free training journal."""

CSS = """
*{box-sizing:border-box}
body{margin:auto;max-width:990px;padding:0 24px;background:#f4f4ec;color:#183833;
 font:16px/1.45 system-ui,sans-serif;overflow-wrap:anywhere}
header,.row,nav{display:flex;justify-content:space-between;align-items:center;gap:8px}
header{padding:24px 0;letter-spacing:.06em}
header strong{font-size:19px}
nav{position:sticky;top:0;background:#f4f4ec;padding:6px 0 14px}
a{border-radius:10px;text-align:center;padding:12px 0;color:#183833;
 font-weight:600;flex:1;text-decoration:none}
a:hover,summary:hover{background:#e1e9db}
a[aria-current=page],button{background:#173e38;color:#fff}
main{display:grid;grid-template-columns:minmax(0,2fr) minmax(0,3fr);gap:20px;align-items:start}
aside,article{border-radius:18px;padding:20px}
aside{background:#173e38;color:#f7fbea}
aside small{color:#cced8e}
aside .row{border-top:1px solid #52736b;padding:10px 0}
h1{font-size:44px;letter-spacing:-.05em;margin:0}
h2{font-size:19px;margin:20px 0 10px}
section>h2:first-child{margin-top:0}
article{background:white;margin:0 0 12px;border:1px solid #dce2d6}
article .row{font-size:21px;line-height:1.22;margin:6px 0 14px}
.row b{white-space:nowrap}
.focus{background:#f1f7ea;padding:14px 16px;border-radius:12px;margin-bottom:14px}
.focus p{margin:5px 0 0}
.lifts{list-style:none;padding:0;margin:0 0 10px;counter-reset:lift}
.lifts li{display:grid;grid-template-columns:26px 1fr;gap:2px 8px;
 padding:10px 0;border-bottom:1px solid #e2e9df;align-items:center}
.lifts li:not(.instruction){counter-increment:lift}
.lifts li:not(.instruction)::before{content:counter(lift,decimal-leading-zero);grid-row:1/3;
 font-size:14px;color:#537668;font-variant-numeric:tabular-nums}
.lifts span{grid-column:2;color:#386359;font-size:15px;font-variant-numeric:tabular-nums}
.lifts li.instruction{display:block;color:#506860;font-size:15px;font-weight:600}
article b{font-size:16px;background:#e0f4bf;padding:4px 10px;border-radius:8px}
small,footer{font-size:14px;color:#506860}
summary{font-weight:600;color:#13584b;padding:12px 0;cursor:pointer}
p:last-child{margin-bottom:0}
form{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
label{font-size:14px;font-weight:600}
input,select,button{display:block;width:100%;padding:11px;border:1px solid #a0b8ae;
 border-radius:8px;font:16px system-ui;margin-top:4px}
input,select{background:white;color:inherit}
form small,button{grid-column:1/-1}
button{cursor:pointer;font-weight:600}
dt{font-weight:600}
dd{margin:0 0 8px 14px}
[role=status]{padding:12px;border-radius:10px;background:#e0f4bf}
footer{padding:26px 0}
nav{z-index:2}
.progress{display:flex;flex-direction:column;align-items:stretch;gap:12px}
.progress section{order:-1;font-size:14px;font-variant-numeric:tabular-nums}
.progress aside:before{content:"Today";color:#cced8e;margin-right:12px}
.progress aside h1{display:none}
.progress h1{font-size:clamp(22px,3vw,32px);letter-spacing:-.035em}
.progress h2{margin:0 0 5px}
.progress section p{line-height:1.55;color:#435e57}
.toolbar,.links,.legend{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.toolbar{justify-content:space-between}
.toolbar form{display:flex;gap:6px;max-width:100%}
.toolbar form>*{font-size:14px;padding:8px;width:auto;min-width:0}
.links{margin:12px 0 18px;gap:8px}
.links a{flex:none;padding:7px 12px;background:#e0eadc}
.links a:hover{background:#c6e0bc}
.metrics,.panels,.efforts{display:grid;gap:12px}
.metrics{background:#173e38;color:white;border-radius:18px;padding:20px;
 grid-template-columns:repeat(4,1fr);margin-bottom:12px}
.metrics strong,.efforts strong{display:block;font-size:26px;letter-spacing:-.04em}
.metrics small{color:#cbed9d;font-size:13px}
.panels{grid-template-columns:minmax(0,1.6fr) minmax(0,1fr);margin-bottom:12px}
.panels article{margin:0}
.legend{font-size:12px;gap:4px 12px}
.legend i{display:inline-block;width:10px;height:10px;margin-right:5px;border-radius:3px}
.bars{display:flex;gap:2%;height:165px;margin:42px 0 37px;border-bottom:1px solid #bccfc5;
 background:repeating-linear-gradient(to top,#e9eeeb 0 1px,transparent 1px 25%)}
.bars>div{flex:1;min-width:0;display:flex;flex-direction:column;justify-content:end;
 position:relative;text-align:center;font-size:12px;font-weight:600}
.bars i,.bars span{flex-shrink:0}
.bars i:first-of-type{border-radius:4px 4px 0 0}
.bars small{position:absolute;top:103%;width:100%;font-size:11px;font-weight:400}
.bars>div:hover,.grid i:hover{outline:2px solid #173e38}
.grid{display:flex;gap:4px;margin:18px 0 12px}
.grid div{flex:1;display:grid;gap:4px;grid-auto-rows:19px}
.grid i,.zone div,.zone i{display:block;background:#eef2ef;border-radius:4px}
i.shade1{background:#b7dcac}i.shade2{background:#51ac8b}i.shade3{background:#15594d}
.zone{display:grid;grid-template-columns:24px 1fr 52px 62px;align-items:center;
 gap:4px;font-size:13px;text-align:right;margin:7px 0}
.zone div,.zone i{height:10px}
.efforts{grid-template-columns:repeat(auto-fit,minmax(min(230px,100%),1fr))}
.efforts svg{width:100%;fill:#157a70;background:#eff6ed;border-radius:12px;margin-top:8px}
@media(max-width:830px){
 .panels{grid-template-columns:minmax(0,1fr)}
 .metrics{grid-template-columns:1fr 1fr;padding:16px}
}
@media(max-width:680px){
 nav a{font-size:13px}
 .bars>div{font-size:10px}
 .bars small{font-size:10px;white-space:nowrap;width:auto;left:50%;transform:translateX(-50%)}
 .bars>div:nth-child(even) small{display:none}
 .metrics strong{font-size:22px}
 .links a{font-size:13px;padding:8px}
 body{padding:0 14px}
 main{display:block}
 aside{margin-bottom:14px}
 aside,article{padding:16px}
 header{padding:15px 0 6px}
 h1{font-size:34px}
 nav{gap:2px}
}
@media(max-width:360px){form{grid-template-columns:minmax(0,1fr)}}
"""
