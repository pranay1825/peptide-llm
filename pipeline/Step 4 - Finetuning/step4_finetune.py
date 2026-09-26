"""
Step 4: Fine-Tune ESM-2 on GO Annotations (WITH MID-EPOCH CHECKPOINTING)
----------------------------------------------------------------------------
Same design as before (classification head, BCEWithLogitsLoss, partial
fine-tuning, early stopping), PLUS mid-epoch checkpointing:

    Problem this fixes: with ~498,639 training examples at batch size 16,
    a single epoch is ~31,165 batches. If a PBS job's walltime runs out
    before a full epoch completes, the OLD version's per-epoch-only
    checkpointing saves nothing -- every re-run restarts epoch 1 from
    scratch, appearing to "get stuck at the same point" every time.

    Fix: save a checkpoint every CHECKPOINT_EVERY_N_BATCHES batches
    WITHIN an epoch (not just at epoch boundaries), including optimizer
    state (needed for correct resume, not just model weights). On
    restart, if a mid-epoch checkpoint exists for the current epoch,
    resume from that batch offset instead of the epoch's start.

REQUIRES A GPU RUNTIME.

Output (saved to DRIVE_DIR):
    checkpoints/finetune_checkpoint_epoch{N}.pt  -> full model, per COMPLETED epoch
    checkpoints/mid_epoch_checkpoint.pt          -> model+optimizer, mid-epoch
    mid_epoch_state.json                         -> epoch/batch/loss-so-far for resume
    best_finetuned_encoder.pt                    -> encoder only, best val loss
    training_log.json                            -> loss history per completed epoch
    finetune_resume_state.json                   -> tracks last COMPLETED epoch
"""

import json
import os
import time
import torch
import torch.nn as nn
from torch.utils.data import Dataset, DataLoader
from transformers import AutoTokenizer, AutoModel

DRIVE_DIR = os.path.expanduser("~/peptide_llm")
TRAIN_FILE = os.path.join(DRIVE_DIR, "train_data.json")
VAL_FILE = os.path.join(DRIVE_DIR, "val_data.json")
GO_VOCAB_FILE = os.path.join(DRIVE_DIR, "go_vocab.json")

CHECKPOINT_DIR = os.path.join(DRIVE_DIR, "checkpoints")
BEST_ENCODER_FILE = os.path.join(DRIVE_DIR, "best_finetuned_encoder.pt")
LOG_FILE = os.path.join(DRIVE_DIR, "training_log.json")
RESUME_STATE_FILE = os.path.join(DRIVE_DIR, "finetune_resume_state.json")

MID_EPOCH_CKPT_FILE = os.path.join(CHECKPOINT_DIR, "mid_epoch_checkpoint.pt")
MID_EPOCH_STATE_FILE = os.path.join(DRIVE_DIR, "mid_epoch_state.json")

MODEL_NAME = "/nfsroot/data/home/randheer/peptide_llm/esm2_t12_35M_UR50D"
MAX_SEQ_LEN = 512
BATCH_SIZE = 16
LEARNING_RATE = 2e-5
NUM_EPOCHS = 10
UNFREEZE_LAST_N_LAYERS = 3
EARLY_STOP_PATIENCE = 3
CHECKPOINT_EVERY_N_BATCHES = 500   # save progress this often WITHIN an epoch


# -----------------------------
# Dataset (sparse label_indices -> dense vector, one at a time)
# -----------------------------
class PeptideGODataset(Dataset):
    def __init__(self, data, num_go_terms):
        self.data = data
        self.num_go_terms = num_go_terms

    def __len__(self):
        return len(self.data)

    def __getitem__(self, idx):
        entry = self.data[idx]
        label_vector = torch.zeros(self.num_go_terms, dtype=torch.float32)
        label_vector[entry["label_indices"]] = 1.0
        return entry["sequence"], label_vector


def make_collate_fn(tokenizer):
    def collate(batch):
        sequences, labels = zip(*batch)
        inputs = tokenizer(
            list(sequences), return_tensors="pt", padding=True,
            truncation=True, max_length=MAX_SEQ_LEN
        )
        labels = torch.stack(labels)
        return inputs, labels
    return collate


# -----------------------------
# Model: ESM-2 encoder + classification head
# -----------------------------
class ESM2GOClassifier(nn.Module):
    def __init__(self, base_model, hidden_dim, num_go_terms):
        super().__init__()
        self.encoder = base_model
        self.classifier = nn.Linear(hidden_dim, num_go_terms)

    def mean_pool(self, token_embeddings, attention_mask):
        mask = attention_mask.clone()
        mask[:, 0] = 0  # CLS
        seq_lengths = attention_mask.sum(dim=1)
        for i, length in enumerate(seq_lengths):
            mask[i, length - 1] = 0  # EOS, per-sequence within padded batch

        mask = mask.unsqueeze(-1).expand(token_embeddings.size()).float()
        summed = torch.sum(token_embeddings * mask, dim=1)
        counts = torch.clamp(mask.sum(dim=1), min=1e-9)
        return summed / counts

    def forward(self, input_ids, attention_mask):
        outputs = self.encoder(input_ids=input_ids, attention_mask=attention_mask)
        pooled = self.mean_pool(outputs.last_hidden_state, attention_mask)
        logits = self.classifier(pooled)
        return logits


def freeze_layers(model, unfreeze_last_n):
    for param in model.encoder.parameters():
        param.requires_grad = False

    layers = model.encoder.encoder.layer
    total_layers = len(layers)
    for i, layer in enumerate(layers):
        if i >= total_layers - unfreeze_last_n:
            for param in layer.parameters():
                param.requires_grad = True

    trainable = sum(p.numel() for p in model.parameters() if p.requires_grad)
    total = sum(p.numel() for p in model.parameters())
    print(f"Trainable params: {trainable:,} / {total:,} ({100*trainable/total:.1f}%)")


# -----------------------------
# Mid-epoch checkpoint helpers
# -----------------------------
def save_mid_epoch_checkpoint(model, optimizer, epoch, batch_idx, loss_sum, loss_count):
    os.makedirs(CHECKPOINT_DIR, exist_ok=True)
    torch.save({
        "model_state_dict": model.state_dict(),
        "optimizer_state_dict": optimizer.state_dict(),
    }, MID_EPOCH_CKPT_FILE)

    with open(MID_EPOCH_STATE_FILE, "w") as f:
        json.dump({
            "epoch": epoch,
            "batch_idx": batch_idx,
            "loss_sum": loss_sum,
            "loss_count": loss_count,
        }, f)


def load_mid_epoch_state():
    if os.path.exists(MID_EPOCH_STATE_FILE) and os.path.exists(MID_EPOCH_CKPT_FILE):
        with open(MID_EPOCH_STATE_FILE, "r") as f:
            return json.load(f)
    return None


def clear_mid_epoch_checkpoint():
    """Called once a full epoch completes -- the per-epoch checkpoint takes over."""
    if os.path.exists(MID_EPOCH_CKPT_FILE):
        os.remove(MID_EPOCH_CKPT_FILE)
    if os.path.exists(MID_EPOCH_STATE_FILE):
        os.remove(MID_EPOCH_STATE_FILE)


# -----------------------------
# Training loop (WITH mid-epoch checkpointing + resume)
# -----------------------------
def run_training_epoch(model, dataloader, device, criterion, optimizer, epoch,
                        resume_batch=0, resume_loss_sum=0.0, resume_loss_count=0):
    model.train()

    loss_sum = resume_loss_sum
    loss_count = resume_loss_count
    start_time = time.time()

    for batch_idx, (inputs, labels) in enumerate(dataloader):
        if batch_idx < resume_batch:
            continue  # fast-forward past already-completed batches this epoch

        inputs = {k: v.to(device) for k, v in inputs.items()}
        labels = labels.to(device)

        logits = model(inputs["input_ids"], inputs["attention_mask"])
        loss = criterion(logits, labels)

        optimizer.zero_grad()
        loss.backward()
        optimizer.step()

        loss_sum += loss.item()
        loss_count += 1

        if (batch_idx + 1) % CHECKPOINT_EVERY_N_BATCHES == 0:
            save_mid_epoch_checkpoint(model, optimizer, epoch, batch_idx + 1, loss_sum, loss_count)
            elapsed = time.time() - start_time
            print(f"  [epoch {epoch}] batch {batch_idx+1}/{len(dataloader)} | "
                  f"running avg loss={loss_sum/loss_count:.4f} | {elapsed/60:.1f} min elapsed")

    return loss_sum / loss_count if loss_count > 0 else 0.0


def run_val_epoch(model, dataloader, device, criterion):
    model.eval()
    total_loss = 0.0
    num_batches = 0

    with torch.no_grad():
        for inputs, labels in dataloader:
            inputs = {k: v.to(device) for k, v in inputs.items()}
            labels = labels.to(device)
            logits = model(inputs["input_ids"], inputs["attention_mask"])
            loss = criterion(logits, labels)
            total_loss += loss.item()
            num_batches += 1

    return total_loss / num_batches


def load_resume_state():
    if os.path.exists(RESUME_STATE_FILE):
        with open(RESUME_STATE_FILE, "r") as f:
            return json.load(f)
    return {"last_completed_epoch": 0, "best_val_loss": float("inf"), "epochs_without_improvement": 0}


def save_resume_state(state):
    with open(RESUME_STATE_FILE, "w") as f:
        json.dump(state, f)


def main():
    os.makedirs(CHECKPOINT_DIR, exist_ok=True)

    if not torch.cuda.is_available():
        print("WARNING: no GPU detected. Fine-tuning on CPU is impractical at this scale.")

    with open(TRAIN_FILE, "r") as f:
        train_data = json.load(f)
    with open(VAL_FILE, "r") as f:
        val_data = json.load(f)
    with open(GO_VOCAB_FILE, "r") as f:
        go_vocab = json.load(f)

    num_go_terms = len(go_vocab)
    print(f"Train: {len(train_data)} | Val: {len(val_data)} | GO terms: {num_go_terms}")

    device = "cuda" if torch.cuda.is_available() else "cpu"

    tokenizer = AutoTokenizer.from_pretrained(MODEL_NAME)
    base_model = AutoModel.from_pretrained(MODEL_NAME)
    hidden_dim = base_model.config.hidden_size

    model = ESM2GOClassifier(base_model, hidden_dim, num_go_terms).to(device)
    freeze_layers(model, UNFREEZE_LAST_N_LAYERS)

    train_dataset = PeptideGODataset(train_data, num_go_terms)
    val_dataset = PeptideGODataset(val_data, num_go_terms)
    collate_fn = make_collate_fn(tokenizer)

    train_loader = DataLoader(train_dataset, batch_size=BATCH_SIZE, shuffle=True, collate_fn=collate_fn)
    val_loader = DataLoader(val_dataset, batch_size=BATCH_SIZE, shuffle=False, collate_fn=collate_fn)

    criterion = nn.BCEWithLogitsLoss()
    optimizer = torch.optim.AdamW(
        [p for p in model.parameters() if p.requires_grad], lr=LEARNING_RATE
    )

    # Resume from last COMPLETED epoch
    resume_state = load_resume_state()
    start_epoch = resume_state["last_completed_epoch"] + 1
    best_val_loss = resume_state["best_val_loss"]
    epochs_without_improvement = resume_state["epochs_without_improvement"]

    if start_epoch > 1:
        last_ckpt = os.path.join(CHECKPOINT_DIR, f"finetune_checkpoint_epoch{start_epoch-1}.pt")
        if os.path.exists(last_ckpt):
            model.load_state_dict(torch.load(last_ckpt, map_location=device))
            print(f"Resumed from COMPLETED epoch: {start_epoch-1}")

    # Check for a MID-epoch checkpoint matching the epoch we're about to run
    mid_epoch_state = load_mid_epoch_state()
    resume_batch = 0
    resume_loss_sum = 0.0
    resume_loss_count = 0

    if mid_epoch_state and mid_epoch_state["epoch"] == start_epoch:
        print(f"Found MID-epoch checkpoint for epoch {start_epoch} at batch {mid_epoch_state['batch_idx']} -- resuming from there.")
        ckpt = torch.load(MID_EPOCH_CKPT_FILE, map_location=device)
        model.load_state_dict(ckpt["model_state_dict"])
        optimizer.load_state_dict(ckpt["optimizer_state_dict"])
        resume_batch = mid_epoch_state["batch_idx"]
        resume_loss_sum = mid_epoch_state["loss_sum"]
        resume_loss_count = mid_epoch_state["loss_count"]

    log = []
    if os.path.exists(LOG_FILE):
        with open(LOG_FILE, "r") as f:
            log = json.load(f)

    for epoch in range(start_epoch, NUM_EPOCHS + 1):
        start = time.time()

        train_loss = run_training_epoch(
            model, train_loader, device, criterion, optimizer, epoch,
            resume_batch=resume_batch, resume_loss_sum=resume_loss_sum, resume_loss_count=resume_loss_count
        )
        # Only the first epoch we run in this process might resume mid-epoch;
        # subsequent epochs in the same run always start fresh from batch 0.
        resume_batch, resume_loss_sum, resume_loss_count = 0, 0.0, 0

        val_loss = run_val_epoch(model, val_loader, device, criterion)

        elapsed = time.time() - start
        print(f"Epoch {epoch}/{NUM_EPOCHS} | train_loss={train_loss:.4f} | "
              f"val_loss={val_loss:.4f} | {elapsed/60:.1f} min")

        # Full epoch completed -- clear the mid-epoch checkpoint, save the real one
        clear_mid_epoch_checkpoint()

        log.append({"epoch": epoch, "train_loss": train_loss, "val_loss": val_loss})
        with open(LOG_FILE, "w") as f:
            json.dump(log, f, indent=2)

        ckpt_path = os.path.join(CHECKPOINT_DIR, f"finetune_checkpoint_epoch{epoch}.pt")
        torch.save(model.state_dict(), ckpt_path)

        if val_loss < best_val_loss:
            best_val_loss = val_loss
            epochs_without_improvement = 0
            torch.save(model.encoder.state_dict(), BEST_ENCODER_FILE)
            print(f"  -> New best val_loss. Saved encoder to {BEST_ENCODER_FILE}")
        else:
            epochs_without_improvement += 1
            print(f"  -> No improvement ({epochs_without_improvement}/{EARLY_STOP_PATIENCE})")

        save_resume_state({
            "last_completed_epoch": epoch,
            "best_val_loss": best_val_loss,
            "epochs_without_improvement": epochs_without_improvement,
        })

        if epochs_without_improvement >= EARLY_STOP_PATIENCE:
            print(f"\nEarly stopping at epoch {epoch} — val_loss stopped improving.")
            break

    print(f"\nTraining complete. Best val_loss: {best_val_loss:.4f}")
    print(f"Best fine-tuned encoder saved at: {BEST_ENCODER_FILE}")


if __name__ == "__main__":
    main()
