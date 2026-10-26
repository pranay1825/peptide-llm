KOfam KO assignment for the Swiss-Prot proteins without a KEGG KO  (HPC job, PBS)
=================================================================================

What this does
  151,203 of the 575,503 proteins in the knowledge graph have no KEGG Orthology (KO) group,
  mostly because their organism is not in KEGG. KofamScan's method assigns KOs from the sequence
  alone: each KO has a profile HMM and its own score threshold (KOfam, made by KEGG). This job
  searches every protein against every profile with HMMER and applies those thresholds, exactly as
  KofamScan does for the hits it marks with "*". 10,000 proteins whose KEGG KOs are known are
  included to measure agreement with KEGG.

What is in here
  sequences.fasta            161,203 proteins (151,203 without a KO + 10,000 validation, 56.5 M residues)
  validation_kegg_kos.tsv    KEGG's KOs for the 10,000 validation proteins
  db/profiles.tar.gz         KOfam profile HMMs (one per KO), KEGG, Sept 2026
  db/ko_list.gz              per-KO score thresholds and definitions
  hmmer/bin/hmmsearch        HMMER 3.4, Linux x86-64 build (needs only glibc >= 2.17)
  hmmer/hmmer-3.4.tar.gz     HMMER source, used only if the bundled binary does not run
  prepare.sh                 one-time setup: checks HMMER, unpacks the profiles, makes the chunks
  make_chunks.py             splits the 26,587 profiles that have a threshold into 64 chunks
  kofam_array.pbs            the PBS array job: one task per chunk, 8 cores each
  run_without_pbs.sh         alternative: run all chunks in turn on one machine / interactive node
  check_progress.sh          how many chunks are done, which are missing
  kofam_assign.py            applies the thresholds -> kofam_predicted.tsv + kofam_summary.txt
  Python scripts need only python3 (3.6+) with the standard library. No internet access needed.

Steps
  1. Copy kofam_job.tar (1.6 GB) to the cluster (WinSCP, or from WSL/PowerShell):
         scp kofam_job.tar <user>@<cluster>:~/
     check it arrived intact and unpack it:
         sha256sum kofam_job.tar        (compare with kofam_job.tar.sha256)
         tar -xf kofam_job.tar && cd kofam_job

  2. One-time setup (a few minutes):
         bash prepare.sh
     Disk: about 16 GB free while it runs (it unpacks 7 GB of profiles, writes 7 GB of chunks, then
     deletes the unpacked profiles), about 9 GB afterwards. Put the folder on scratch if home is small.

  3. Check the top of kofam_array.pbs for your cluster:
       - PBS Pro uses "#PBS -J 0-63" and "select=..."; Torque uses "#PBS -t 0-63" and
         "nodes=1:ppn=8" (the file shows both).
       - add "#PBS -q <queue>" if your cluster needs one; this is CPU-only work, no GPU.
     Then submit:
         qsub kofam_array.pbs

  4. Follow progress:
         qstat -u $USER          (or qstat -t for array tasks)
         bash check_progress.sh
     If some tasks fail or run out of time, just qsub kofam_array.pbs again: finished chunks are skipped.

  5. When all 64 chunks are done:
         python3 kofam_assign.py
     This writes kofam_predicted.tsv (all assignments) and kofam_summary.txt (coverage + validation).

  6. Bring back these two files (a few MB):
         kofam_predicted.tsv   kofam_summary.txt
     to C:\Users\prana\Documents\LLM\Server_files\kofam_job\ and they will be loaded into the
     knowledge graph as *predicted* KO links, labelled as such in the app.

  Without PBS (e.g. inside "qsub -I", or on the PC overnight):
         bash run_without_pbs.sh          (THREADS=16 bash run_without_pbs.sh to set the cores)

Expected cost
  Measured on the PC (8 threads): one real chunk (416 profiles) against 2,000 random sequences in 11 s,
  so about 15 min per chunk for all 161,203 sequences. The full job is about 20 CPU-hours: roughly
  10-15 min per chunk with 8 cores, so the whole array finishes in well
  under an hour if the tasks run in parallel. The walltime is set to 6 h to be safe. Memory is small
  (< 1 GB per task). Results are a few hundred MB of tables in results/.

Test run (400 profiles, 3,149 sequences)
  - 98.5% of the KOs assigned to validation proteins match KEGG's own; 95% of validation proteins
    whose KO was among the 400 profiles got it.
  - Optimistic: KOfam's profiles are built from KEGG genes, which include the validation proteins.
    For proteins from organisms outside KEGG, expect somewhat lower agreement.
  - Very short peptides often score below the thresholds and get no KO.

Licence
  KOfam profiles and KO definitions are KEGG data (Kanehisa Laboratories): free for academic use,
  not for redistribution. Keep this bundle and its results private, like the rest of the KEGG layer.
