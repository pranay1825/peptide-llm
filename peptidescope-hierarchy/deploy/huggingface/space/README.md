---
title: PeptideScope
emoji: 🧬
colorFrom: indigo
colorTo: green
sdk: docker
app_port: 7860
pinned: false
short_description: Evidence-grounded peptide function annotation
---

# PeptideScope

Paste a peptide or protein sequence and get its likely function, with the evidence behind every claim:

1. A fine-tuned ESM-2 encoder embeds the sequence and finds the most similar Swiss-Prot proteins (FAISS, 572,819 proteins).
2. A Protein → GO knowledge graph ranks their Gene Ontology terms by how many neighbours carry them.
3. UniProt records and PubMed abstracts cited by those neighbours are collected.
4. A language model writes a six-part annotation using only that evidence, and answers follow-up questions from it.

Sign-in is required. Ask the maintainer for an account.
