# Backend reference (index)

[English](README.en.md)

| Backend | Gate | Key | Capability |
|---|---|---|---|
| `zotero_local` | none | `a local Zotero item key` | attachment,read,write |
| `arxiv` | none | `an arXiv id (the stored key drops any version suffix)` | attachment,read |
| `crossref` | none | `a DOI, doi:<DOI>, a doi.org URL or crossref:<DOI>` | read,refs |
| `openalex` | none | `a DOI, a doi.org URL, an openalex.org work URL or a bare W-id` | citing,read,refs,related |
| `openlibrary` | none | `an OL… id, or a /works/OL… / /books/OL… key` | read |
| `uspto` | none | `a patent number` | read |
| `cnki` | browser | `a CNKI result URL, or free text to run as a search` | read |
| `douban` | browser | `a subject id, douban/<id>, subject/<id> or a Douban book URL` | read |
| `scihub` | ddos-guard | `a DOI, doi:<DOI>, a doi.org URL or scihub/<DOI>` | read |
| `zlibrary` | browser | `a book hash, book/<hash>, zlibrary/<path> or a Z-Library URL` | read |
| `doaj` | none | `a DOI, doaj/<DOI>, a doi.org URL or a fulltext URL` | read |
| `europepmc` | none | `a DOI, a PMC/PMID, europepmc/<id> or an article URL` | citing,read,refs |
| `doab` | anubis | `a handle, doab/<handle> or a DOAB handle URL` | read |
| `zenodo` | none | `a numeric record id, zenodo/<id>, a zenodo.org record URL or a DOI` | read |
| `semanticscholar` | none | `a DOI, a 40-character paper id or a paper URL` | citing,read,refs,related |
| `opencitations` | none | `a DOI, doi:<DOI>, a doi.org URL or opencitations:<DOI>` | citing,refs |
| `sciencedirect` | cf | `a DOI, a PII or a ScienceDirect URL` | read |
| `wiley` | cf | `a DOI, wiley:<DOI> or a Wiley article URL` | read |
| `springer` | cf | `a DOI, springer:<DOI> or a SpringerLink article URL` | read |
| `cambridge` | cf | `a DOI, cambridge:<DOI> or Cambridge Core URL` | read |
| `aip` | cf | `a DOI, aip:<DOI> or AIP article URL` | read |
| `acm` | cf | `a DOI, acm:<DOI> or ACM Digital Library URL` | read |
| `aps` | cf | `a DOI, aps:<DOI> or APS article URL` | read |
| `iop` | cf | `a DOI, iop:<DOI> or IOPscience article URL` | read |
| `tandf` | cf | `a DOI, tandf:<DOI> or Taylor & Francis URL` | read |
| `aiaa` | cf | `a DOI, aiaa:<DOI> or AIAA article URL` | read |
| `ieee` | waf | `a DOI, ieee:<DOI> or IEEE Xplore article URL` | read |
