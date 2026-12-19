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
@media(max-width:680px){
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
