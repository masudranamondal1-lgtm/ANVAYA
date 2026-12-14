"""Save the page you are looking at as a PNG or JPEG image (the whole page, not only the visible part).
The image is made in the browser from what is on screen; nothing is sent anywhere. The Reader draws its own page image
(ui/reader_page.py), because its text lives in a sealed component the browser cannot copy."""
from __future__ import annotations

import json

import streamlit as st
import streamlit.components.v1 as components

from utils import i18n

_HTML = """<style>body{margin:0;font-family:system-ui,sans-serif}button{width:48%%;padding:7px 4px;border:1px solid #bbb;border-radius:8px;
background:transparent;color:inherit;cursor:pointer;font-size:13px}button:hover{border-color:#2F6B55}#m{font-size:11px;opacity:.7;padding-top:4px}</style>
<button id="p">%(png)s</button> <button id="j">%(jpeg)s</button><div id="m"></div>
<script>
const msg=document.getElementById('m');
function lib(){return window.html2canvas?Promise.resolve():new Promise((ok,no)=>{const s=document.createElement('script');s.src='/app/static/vendor/html2canvas.min.js';s.onload=ok;s.onerror=no;document.head.appendChild(s);});}
async function snap(fmt){
  try{
    msg.textContent='%(busy)s';
    await lib();
    const doc=window.parent.document;
    const target=doc.querySelector('[data-testid="stMainBlockContainer"]')||doc.querySelector('[data-testid="stMain"]');
    const bg=window.parent.getComputedStyle(doc.querySelector('.stApp')||doc.body).backgroundColor||'#ffffff';
    const canvas=await html2canvas(target,{scale:Math.min(2,window.parent.devicePixelRatio||1.5),useCORS:true,backgroundColor:bg,logging:false,
      windowWidth:window.parent.innerWidth,windowHeight:target.scrollHeight,
      onclone:(d)=>{for(const s of ['[data-testid="stMain"]','[data-testid="stAppViewContainer"]','.stApp']){const e=d.querySelector(s);if(e){e.style.overflow='visible';e.style.height='auto';e.style.maxHeight='none';}}}});
    const mime=fmt==='jpeg'?'image/jpeg':'image/png';
    const a=document.createElement('a');
    a.href=canvas.toDataURL(mime,0.92);
    a.download='anvaya_page_'+new Date().toISOString().slice(0,10)+(fmt==='jpeg'?'.jpg':'.png');
    a.click();
    msg.textContent='';
  }catch(e){msg.textContent='%(fail)s';}
}
document.getElementById('p').onclick=()=>snap('png');
document.getElementById('j').onclick=()=>snap('jpeg');
</script>"""


def render() -> None:
    tr = i18n.tr
    labels = {"png": tr("Page as PNG"), "jpeg": tr("Page as JPEG"), "busy": tr("Preparing the image …"), "fail": tr("The page could not be saved as an image.")}
    components.html(_HTML % {k: json.dumps(v)[1:-1] for k, v in labels.items()}, height=62)
