# Backend reference (index)

[中文](README.md)

Clearance cookies are usually HttpOnly, so a hand-copied `Cookie:` header loses them; export a Netscape `cookies.txt` and point `cookie_file` at it (`#HttpOnly_` lines are read).
`cookie` and `user_agent` must be set as a pair: clearance is bound to the UA and the egress IP.

| Backend | Gate | Key | Capability |
|---|---|---|---|
| [`zotero_local`](zotero_local.en.md) | none | `a local Zotero item key` | attachment,read,write |
| [`arxiv`](arxiv.en.md) | none | `an arXiv id (the stored key drops any version suffix)` | attachment,read |
| [`crossref`](crossref.en.md) | none | `a DOI, doi:<DOI>, a doi.org URL or crossref:<DOI>` | read,refs |
| [`openalex`](openalex.en.md) | none | `a DOI, a doi.org URL, an openalex.org work URL or a bare W-id` | citing,read,refs,related |
| [`openlibrary`](openlibrary.en.md) | none | `an OL… id, or a /works/OL… / /books/OL… key` | read |
| [`uspto`](uspto.en.md) | none | `a patent number` | read |
| [`cnki`](cnki.en.md) | browser | `a CNKI result URL, or free text to run as a search` | read |
| [`douban`](douban.en.md) | browser | `a subject id, douban/<id>, subject/<id> or a Douban book URL` | read |
| [`scihub`](scihub.en.md) | ddos-guard | `a DOI, doi:<DOI>, a doi.org URL or scihub/<DOI>` | read |
| [`zlibrary`](zlibrary.en.md) | browser | `a book hash, book/<hash>, zlibrary/<path> or a Z-Library URL` | read |
| [`doaj`](doaj.en.md) | none | `a DOI, doaj/<DOI>, a doi.org URL or a fulltext URL` | read |
| [`europepmc`](europepmc.en.md) | none | `a DOI, a PMC/PMID, europepmc/<id> or an article URL` | citing,read,refs |
| [`doab`](doab.en.md) | anubis | `a handle, doab/<handle> or a DOAB handle URL` | read |
| [`zenodo`](zenodo.en.md) | none | `a numeric record id, zenodo/<id>, a zenodo.org record URL or a DOI` | read |
| [`semanticscholar`](semanticscholar.en.md) | none | `a DOI, a 40-character paper id or a paper URL` | citing,read,refs,related |
| [`opencitations`](opencitations.en.md) | none | `a DOI, doi:<DOI>, a doi.org URL or opencitations:<DOI>` | citing,refs |
| [`sciencedirect`](sciencedirect.en.md) | cf | `a DOI, a PII or a ScienceDirect URL` | read |
| [`wiley`](wiley.en.md) | cf | `a DOI, wiley:<DOI> or a Wiley article URL` | read |
| [`springer`](springer.en.md) | cf | `a DOI, springer:<DOI> or a SpringerLink article URL` | read |
| [`cambridge`](cambridge.en.md) | cf | `a DOI, cambridge:<DOI> or Cambridge Core URL` | read |
| [`aip`](aip.en.md) | cf | `a DOI, aip:<DOI> or AIP article URL` | read |
| [`acm`](acm.en.md) | cf | `a DOI, acm:<DOI> or ACM Digital Library URL` | read |
| [`aps`](aps.en.md) | cf | `a DOI, aps:<DOI> or APS article URL` | read |
| [`iop`](iop.en.md) | cf | `a DOI, iop:<DOI> or IOPscience article URL` | read |
| [`tandf`](tandf.en.md) | cf | `a DOI, tandf:<DOI> or Taylor & Francis URL` | read |
| [`aiaa`](aiaa.en.md) | cf | `a DOI, aiaa:<DOI> or AIAA article URL` | read |
| [`ieee`](ieee.en.md) | waf | `a DOI, ieee:<DOI> or IEEE Xplore article URL` | read |
