# Compression experiment 

This compression experiment uses Universal Dependencies data, licensed with Creative Commons license:
> Zeman, Daniel; et al., 2026, 
  Universal Dependencies 2.19, LINDAT/CLARIAH-CZ digital library at the Institute of Formal and Applied Linguistics (ÚFAL), 
  http://hdl.handle.net/11234/1-6316.

## Executing

### Requirements

To run this project you need to install an Arch Linux VM image using the .qcow2 format, you can download at [https://gitlab.archlinux.org/archlinux/arch-boxes/-/packages/](https://gitlab.archlinux.org/archlinux/arch-boxes/-/packages/).

You can specify the image name with the `BASE_IMAGE` environment variable.

On the host: a Linux system with QEMU/KVM and 9p support, Python 3.14 or newer, Poetry, Git, OpenSSH, and Ansible. The playbook uses the `community.general` and `ansible.posix` collections. If they are not already installed, run:

```sh
ansible-galaxy collection install -r requirements.yml
```

Your user must have read/write access to `/dev/kvm`.

### Set up a new machine

The repository contains the source code and corpus, but not the VM disk image or generated results. After cloning the repository:

1. Install the host dependencies listed above.
3. Run `./run-vm.sh`; it creates a new project-local overlay, SSH key, and results directory. No key or overlay from another machine is reused.

### Ansible settings

An Ansible playbook configures the Arch Linux QCOW2 image in this directory:

- installing `xz`, `gzip`, `bzip2`, and `lz4` (plus Git);
- deploys this project into `/opt/experiment` from either a local archive or GitHub;
- replaces the previous guest corpus so removed corpora are not retained;
- mounts this directory's `results/` folder at `/opt/experiment/results` in the VM using virtio 9p;
- optionally runs the compression benchmark in the VM when `run_benchmark=true` is passed.

You can use this command to setup the environment:
```sh
ansible-playbook playbook.yml -e deployment_source=git
```

Git deployments fetch the remote `HEAD`, reset `/opt/experiment` to that revision, and remove obsolete untracked files. The shared `results/` directory is ignored by Git and is preserved. Override the repository or revision when needed:

```sh
ansible-playbook playbook.yml \
  -e deployment_source=git \
  -e experiment_repository=https://github.com/Joao-Pedro-P-Holanda/compression-experiment.git \
  -e experiment_ref=main
```

The repository's `.gitignore` also excludes `.vm/`, generated results, and the precompressed corpus artifacts (`.gz`, `.bz2`, `.xz`, and `.lz4`). The original corpus text and CoNLL-U files remain in the repository, and the VM recreates the compressed artifacts during the benchmark.

`run-vm.sh` supplies the required QEMU shared-folder configuration. It creates a project-local SSH key and a QCOW2 overlay in `.vm/`, leaving the original Arch image unchanged. The official basic image does not include cloud-init or Python, so `bootstrap-ssh.sh` uses its default `arch`/`arch` credentials once to authorize the generated key, and the playbook bootstraps Python before running Ansible modules.

## Run the compression benchmark

With `xz`, `gzip`, `bzip2`, and `lz4` available on `PATH`, run:

```sh
poetry run python src/compression_experiment/measure_compression.py
```

The script processes every `*-dev.txt`, `*-test.txt`, and `*-train.txt` below `Corpus/`. For each file and algorithm, it performs one warm-up followed by five timed compression runs and records the mean elapsed time in seconds. It uses each tool's default compression level: LZMA2 preset 6 in an XZ container, gzip level 6, bzip2 level 9, and LZ4 level 1.

Results are written to `results/compression_results.csv`. The `parameters` column contains a JSON-formatted list of the command-line options. Each row is uniquely identified by `original_file` and `algorithm`; sizes are in bytes, and the size reduction is `(original - compressed) / original * 100` percent. Compressed files are kept beside their source text files with `.xz`, `.gz`, `.bz2`, or `.lz4` appended to the original filename.

Use `poetry run python src/compression_experiment/measure_compression.py --help` to change the run counts, corpus directory, or CSV destination.

## Condense the compression results by language

`src/compression_experiment/compression_stats.py` groups `results/compression_results.csv` by language and compression algorithm:

```sh
poetry run python src/compression_experiment/compression_stats.py
```

Results are written to `results/compression-language-statistics.csv` in long format — one row per (language, algorithm, metric) — with the columns `language`, `language_name`, `algorithm`, `metric`, `files`, `total`, `mean`, `median`, `std_dev`, `min` and `max`. The summarized metrics are `original_size_bytes`, `compressed_size_bytes`, `size_reduction_percent` and `compression_time_seconds`.

The averages are unweighted, so every file of a language counts the same. The `total` column is filled for byte sizes and compression time, where summing the values is meaningful. It is empty for `size_reduction_percent`, because adding percentage reductions from different files has no meaningful interpretation.

Use `poetry run python src/compression_experiment/compression_stats.py --help` to change the input file, the output file, or to filter by split (`--split dev|test|train`) and algorithm (`--algorithm lzma2|gzip|bzip2|lz4`).

## Run the corpus statistics

`src/compression_experiment/conllu_info.py` extracts, for every CoNLL-U file under `Corpus/`, the Type-Token Ratio, the average morphological variation, the average word length and the word count:

```sh
poetry run python src/compression_experiment/conllu_info.py
```

Results are written to `results/text-statistics.csv` (one row per file, overwritten on every run). The columns are `corpus`, `language`, `split`, `word_count`, `mean_word_length`, `min_word_length`, `max_word_length`, `type_token_ratio`, `mean_lemma_morphological_variation`, `min_lemma_morphological_variation` and `max_lemma_morphological_variation`.

The morphological variation counts, for every **lemma**, how many distinct feature tuples (Gender, Number, Mood, Person, Tense, VerbForm, Voice) it is observed with. Grouping by lemma gathers all the inflected forms of a lemma together, so the metric measures how rich the inflection is.

The morphological variations are also written per corpus in `results/variations/<corpus>.json` (one file per CoNLL-U file). Each file is a JSON object that maps a lemma to the surface forms observed for it:

```json
{
  "ser": ["é", "são", "serão"]
}
```

Only the tokens with the `ADJ, NOUN, VERB, AUX, DET, NUM, PART, PRON` upos are included. A `NUM` token is included only when its `NumForm` feature is `Word`. The subtokens of a multi-word token contribute their own lemma and form. Use `--variations-dir` to change the output directory or `--no-variations` to skip these files.

Counting rules:

- the word count comes from the official `stats.xml` of the corpus: the `<tokens>` entry of the matching split minus the number of `PUNCT` tokens, which is counted from the CoNLL-U file. A missing `stats.xml` or a missing split entry is an error;
- empty nodes (`15.1`) and the subtokens of multi-word tokens (MWT) are not counted as words;
- a MWT counts as a single word, using its own FORM;
- the morphological variation is the mean number of distinct `(Gender, Number, Mood, Person, Tense, VerbForm, Voice)` combinations per LEMA, restricted to the `ADJ, NOUN, VERB, AUX, DET, NUM, PART, PRON` upos; `NUM` tokens enter only when `NumForm=Word`; `min_lemma_morphological_variation` and `max_lemma_morphological_variation` are the smallest and largest number of combinations found in any LEMA of the corpus;
- `min_word_length` and `max_word_length` are the shortest and the longest word of the corpus, excluding punctuation and `NUM` tokens whose `NumForm` is not `Word`;
- `NUM` tokens excluded from word length and morphological variation still count normally in the word count and TTR;
- every subtoken of a MWT keeps its own feature tuple, bound to its own FORM — the tuples are never combined, so a MWT such as `diz-me` contributes the tuple of `diz` to the FORM `diz` and the tuple of `me` to the FORM `me`;
- when two subtokens disagree on one of those features (common with clitics, where the verb agrees with the subject and the clitic with the object), the disagreement is reported as a warning on stderr and does not affect the metrics. Use `--strict` to stop at the first disagreement, or `--disagreements-csv <file>` to dump every disagreement with the involved subtokens.

Use `poetry run python src/compression_experiment/conllu_info.py --help` to change the corpus directory, the output file, the variations directory, to filter by split (`--split dev|test|train`) or to enable `--strict`.

## Condense the statistics per language

`src/compression_experiment/language_stats.py` condenses `results/text-statistics.csv` into general statistics per language:

```sh
poetry run python src/compression_experiment/language_stats.py
```

Results are written to `results/language-statistics.csv` in long format — one row per (language, metric) — with the columns `language`, `language_name`, `metric`, `files`, `total`, `mean`, `median`, `std_dev`, `min` and `max`. The averages are unweighted, so every file of a language counts the same. The `total` column is only filled for `word_count`, where it is the number of words of the language; summing ratios is meaningless, so it is left empty for the other metrics.

The `min` and `max` columns are the real extremes, not the extremes of the file means: for `mean_word_length` and `mean_lemma_morphological_variation` they come from the `min_*` and `max_*` columns of each corpus, so the minimum is the shortest word (or the least varying LEMA) found anywhere in the language and the maximum is the longest word (or the most varying LEMA). For `word_count` and `type_token_ratio` they are the smallest and largest values across the files of the language.

Use `poetry run python src/compression_experiment/language_stats.py --help` to change the input file, the output file or to filter by split (`--split dev|test|train`).

Run the unit tests with:

```sh
poetry run python -m unittest discover -s tests
```

Run the opt-in end-to-end VM test with:

```sh
RUN_VM_INTEGRATION=1 poetry run python -m unittest tests.test_vm_integration -v
```

The integration test starts the Arch Linux VM when port `2222` is not already in use, authorizes the project SSH key, runs the benchmark through Ansible, and verifies that `results/compression_results.csv` was written on the host through the virtio 9p mount. It uses one timed run and no warmup to keep the smoke test fast. It needs KVM, QEMU, Ansible, and the Arch Linux base image. The VM is stopped automatically when the test started it.

## Start and configure the VM

From this directory, start the VM:

```sh
./run-vm.sh
```

The script uses 2 CPUs and 2 GiB of RAM by default. You can override these with `VM_CPUS` and `VM_MEMORY`, or select a different base image with `BASE_IMAGE`.

On the first boot, open a second terminal in this directory and authorize the generated SSH key:

```sh
./bootstrap-ssh.sh
```

Then configure the VM:

```sh
ansible-playbook playbook.yml
```

To run the compression benchmark in the VM as part of the playbook and save its CSV on the host, add:

```sh
ansible-playbook playbook.yml -e run_benchmark=true
```

The bootstrap script and playbook both wait up to five minutes for SSH, so they can also be started while the VM is booting. They are safe to rerun; later runs use the generated key and do not need the default password.

To log in manually:

```sh
ssh -i .vm/id_ed25519 -p 2222 arch@127.0.0.1
```

Files written by the experiment to `/opt/experiment/results` will appear in the host's `results/` directory. The mount is also added to the guest's `/etc/fstab` so it persists across VM reboots.

To stop the VM, press **Ctrl-a**, then **x** in its QEMU terminal. Runtime state is kept in `.vm/`; delete that directory only if you want to discard the overlay disk, SSH key, and all other VM runtime state.
