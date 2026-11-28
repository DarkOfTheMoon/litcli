# Backend reference (index)

[English](README.en.md)

清关 cookie 多是 HttpOnly，手抄 `Cookie:` 头会漏掉它们；从浏览器扩展或 `curl` 导出 Netscape `cookies.txt` 指给 `cookie_file`（`#HttpOnly_` 行会被读）。
`cookie` 与 `user_agent` 须成对给：清关凭据绑定 UA 与出口 IP。

| Backend | Gate | Key | Capability |
|---|---|---|---|
| [`zotero_local`](zotero_local.md) | none | `a local Zotero item key` | attachment,read,write |
| [`arxiv`](arxiv.md) | none | `an arXiv id (the stored key drops any version suffix)` | attachment,read |
| [`crossref`](crossref.md) | none | `a DOI, doi:<DOI>, a doi.org URL or crossref:<DOI>` | read,refs |
| [`openalex`](openalex.md) | none | `a DOI, a doi.org URL, an openalex.org work URL or a bare W-id` | citing,read,refs,related |
| [`openlibrary`](openlibrary.md) | none | `an OL… id, or a /works/OL… / /books/OL… key` | read |
| [`uspto`](uspto.md) | none | `a patent number` | read |
| [`cnki`](cnki.md) | browser | `a CNKI result URL, or free text to run as a search` | read |
| [`douban`](douban.md) | browser | `a subject id, douban/<id>, subject/<id> or a Douban book URL` | read |
| [`scihub`](scihub.md) | ddos-guard | `a DOI, doi:<DOI>, a doi.org URL or scihub/<DOI>` | read |
| [`zlibrary`](zlibrary.md) | browser | `a book hash, book/<hash>, zlibrary/<path> or a Z-Library URL` | read |
| [`doaj`](doaj.md) | none | `a DOI, doaj/<DOI>, a doi.org URL or a fulltext URL` | read |
| [`europepmc`](europepmc.md) | none | `a DOI, a PMC/PMID, europepmc/<id> or an article URL` | citing,read,refs |
| [`doab`](doab.md) | anubis | `a handle, doab/<handle> or a DOAB handle URL` | read |
| [`zenodo`](zenodo.md) | none | `a numeric record id, zenodo/<id>, a zenodo.org record URL or a DOI` | read |
| [`semanticscholar`](semanticscholar.md) | none | `a DOI, a 40-character paper id or a paper URL` | citing,read,refs,related |
| [`opencitations`](opencitations.md) | none | `a DOI, doi:<DOI>, a doi.org URL or opencitations:<DOI>` | citing,refs |
| [`sciencedirect`](sciencedirect.md) | cf | `a DOI, a PII or a ScienceDirect URL` | read |
| [`wiley`](wiley.md) | cf | `a DOI, wiley:<DOI> or a Wiley article URL` | read |
| [`springer`](springer.md) | cf | `a DOI, springer:<DOI> or a SpringerLink article URL` | read |
| [`cambridge`](cambridge.md) | cf | `a DOI, cambridge:<DOI> or Cambridge Core URL` | read |
| [`aip`](aip.md) | cf | `a DOI, aip:<DOI> or AIP article URL` | read |
| [`acm`](acm.md) | cf | `a DOI, acm:<DOI> or ACM Digital Library URL` | read |
| [`aps`](aps.md) | cf | `a DOI, aps:<DOI> or APS article URL` | read |
| [`iop`](iop.md) | cf | `a DOI, iop:<DOI> or IOPscience article URL` | read |
| [`tandf`](tandf.md) | cf | `a DOI, tandf:<DOI> or Taylor & Francis URL` | read |
| [`aiaa`](aiaa.md) | cf | `a DOI, aiaa:<DOI> or AIAA article URL` | read |
| [`ieee`](ieee.md) | waf | `a DOI, ieee:<DOI> or IEEE Xplore article URL` | read |
