# Interface language files

- `en.json`, `bn.json`: every interface text, by a stable key (`page.review.title`).
  Both files must have the same keys; a test fails otherwise.
- `terminology.json`: the approved English–Bengali glossary (Entity = উপাদান,
  Candidate = সম্ভাব্য উপাদান, Export = রপ্তানি, Reject = নাকচ, Review = পর্যালোচনা …).

Rules
1. Never change a key once it is used; change only its text.
2. Never translate data: entity names, passages, categories you created and
   database values are shown as stored.
3. Keep technical names as they are: TEI/XML, JSON, CSV, GEXF, GeoJSON, SQLite, Wikidata.
4. Bengali is natural চলিত বাংলা. Forbidden: প্রেরণ for Export, পদার্থ or সত্তা for Entity.
5. Write অন্বয় with য + nukta (U+09AF U+09BC), never the single character U+09DF.

To add a text: add the key to both files, then use `t("your.key")` in the code.
To add a term: add it to `terminology.json`, then use `term("your_term")`.
