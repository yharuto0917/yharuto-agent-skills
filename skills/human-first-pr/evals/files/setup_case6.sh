#!/usr/bin/env bash
set -euo pipefail

TARGET_DIR="${1:-$(mktemp -d)}"
mkdir -p "$TARGET_DIR"
cd "$TARGET_DIR"

git init -q
git checkout -b main -q 2>/dev/null || git branch -M main
git config user.name "Test Author"
git config user.email "test@example.com"

mkdir -p internal/repository internal/storage internal/exporter internal/http

cat << 'EOF' > README.md
# Artifact Exporter Service

## Project Conventions
- Every repository method must accept `ctx context.Context` as its first parameter and enforce `tenantID` scoping.
- Repository errors must be wrapped with `fmt.Errorf("repo.<Method>: %w", err)` so callers can inspect sentinel errors via `errors.Is`.
- Exported files must live under `<exportBaseDir>/<tenantID>/`.
EOF

cat << 'EOF' > go.mod
module example.com/artifact-exporter

go 1.22
EOF

cat << 'EOF' > go.sum
example.com/internal-baseline v0.1.0 h1:baselineHash00000000000000000000000000000000=
example.com/internal-baseline v0.1.0/go.mod h1:baselineModHash0000000000000000000000000000=
EOF

cat << 'EOF' > internal/repository/artifact_repo.go
package repository

import (
	"context"
	"errors"
	"fmt"
	"sync"
)

var ErrArtifactNotFound = errors.New("artifact not found")

type Artifact struct {
	ID       string
	TenantID string
	RelPath  string
	Content  []byte
}

type ArtifactRepository interface {
	GetByID(ctx context.Context, tenantID string, id string) (Artifact, error)
}

type InMemoryArtifactRepo struct {
	mu    sync.RWMutex
	items map[string]Artifact
}

func NewInMemoryArtifactRepo(seed []Artifact) *InMemoryArtifactRepo {
	items := make(map[string]Artifact, len(seed))
	for _, item := range seed {
		items[item.TenantID+":"+item.ID] = item
	}
	return &InMemoryArtifactRepo{items: items}
}

func (r *InMemoryArtifactRepo) GetByID(ctx context.Context, tenantID string, id string) (Artifact, error) {
	if err := ctx.Err(); err != nil {
		return Artifact{}, fmt.Errorf("repo.GetByID: %w", err)
	}
	r.mu.RLock()
	defer r.mu.RUnlock()

	art, ok := r.items[tenantID+":"+id]
	if !ok {
		return Artifact{}, fmt.Errorf("repo.GetByID: %w", ErrArtifactNotFound)
	}
	return art, nil
}
EOF

cat << 'EOF' > internal/http/export_handler.go
package httpapi

import (
	"encoding/json"
	"errors"
	"net/http"

	"example.com/artifact-exporter/internal/repository"
)

type ExportHandler struct {
	repo repository.ArtifactRepository
}

func NewExportHandler(repo repository.ArtifactRepository) *ExportHandler {
	return &ExportHandler{repo: repo}
}

type singleExportRequest struct {
	TenantID   string `json:"tenant_id"`
	ArtifactID string `json:"artifact_id"`
}

func (h *ExportHandler) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}

	var req singleExportRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		http.Error(w, "invalid json payload", http.StatusBadRequest)
		return
	}

	art, err := h.repo.GetByID(r.Context(), req.TenantID, req.ArtifactID)
	if err != nil {
		if errors.Is(err, repository.ErrArtifactNotFound) {
			http.Error(w, "artifact not found", http.StatusNotFound)
			return
		}
		http.Error(w, "internal error", http.StatusInternalServerError)
		return
	}

	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(http.StatusOK)
	_ = json.NewEncoder(w).Encode(map[string]any{
		"artifact_id": art.ID,
		"bytes":       len(art.Content),
	})
}
EOF

git add .
git commit -q -m "chore: initial single-artifact repository and HTTP export handler"

git checkout -b feat/batch-artifact-export -q

cat << 'EOF' > go.mod
module example.com/artifact-exporter

go 1.22

require golang.org/x/sync v0.8.0
EOF

python3 - << 'PY'
lines = [
    "example.com/internal-baseline v0.1.0 h1:baselineHash00000000000000000000000000000000=",
    "example.com/internal-baseline v0.1.0/go.mod h1:baselineModHash0000000000000000000000000000=",
    "golang.org/x/sync v0.8.0 h1:3NFvSEYkUoMifnESzZl15y791HH1qU2xm6eCJU5ZPXQ=",
    "golang.org/x/sync v0.8.0/go.mod h1:Czt+wKu1gCyEFDUtn0jG5QVvpJ6rzVqr5aXyt9drQfk=",
]
for i in range(1, 55):
    lines.append(f"golang.org/x/mockdep{i:02d} v0.{i}.0 h1:syntheticHash{i:04d}0000000000000000000000000000=")
    lines.append(f"golang.org/x/mockdep{i:02d} v0.{i}.0/go.mod h1:syntheticMod{i:04d}0000000000000000000000000000=")
with open("go.sum", "w", encoding="utf-8") as f:
    f.write("\n".join(lines) + "\n")
PY

cat << 'EOF' > internal/storage/safe_path.go
package storage

import (
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
)

var (
	ErrPathTraversal = errors.New("path escapes tenant export directory")
	ErrInvalidTenant = errors.New("invalid tenant identifier")
)

// ResolveSafeExportPath constrains relPath strictly inside <baseDir>/<tenantID>/.
func ResolveSafeExportPath(baseDir string, tenantID string, relPath string) (string, error) {
	if tenantID == "" || tenantID == "." || tenantID == ".." ||
		strings.ContainsAny(tenantID, `/\`) {
		return "", fmt.Errorf("storage.ResolveSafeExportPath: %w", ErrInvalidTenant)
	}
	if relPath == "" || filepath.IsAbs(relPath) {
		return "", fmt.Errorf("storage.ResolveSafeExportPath: %w", ErrPathTraversal)
	}

	absBase, err := filepath.Abs(baseDir)
	if err != nil {
		return "", fmt.Errorf("storage.ResolveSafeExportPath: %w", err)
	}

	tenantRoot := filepath.Clean(filepath.Join(absBase, tenantID))
	candidate := filepath.Clean(filepath.Join(tenantRoot, relPath))

	rel, err := filepath.Rel(tenantRoot, candidate)
	if err != nil {
		return "", fmt.Errorf("storage.ResolveSafeExportPath: %w", ErrPathTraversal)
	}
	if rel == "." || rel == ".." || strings.HasPrefix(rel, ".."+string(os.PathSeparator)) {
		return "", fmt.Errorf("storage.ResolveSafeExportPath: %w", ErrPathTraversal)
	}

	return candidate, nil
}
EOF

cat << 'EOF' > internal/repository/artifact_repo.go
package repository

import (
	"context"
	"errors"
	"fmt"
	"sync"
)

var ErrArtifactNotFound = errors.New("artifact not found")

type Artifact struct {
	ID       string
	TenantID string
	RelPath  string
	Content  []byte
}

type ArtifactRepository interface {
	GetByID(ctx context.Context, tenantID string, id string) (Artifact, error)
	ListByIDs(ctx context.Context, tenantID string, ids []string) ([]Artifact, error)
}

type InMemoryArtifactRepo struct {
	mu    sync.RWMutex
	items map[string]Artifact
}

func NewInMemoryArtifactRepo(seed []Artifact) *InMemoryArtifactRepo {
	items := make(map[string]Artifact, len(seed))
	for _, item := range seed {
		items[item.TenantID+":"+item.ID] = item
	}
	return &InMemoryArtifactRepo{items: items}
}

func (r *InMemoryArtifactRepo) GetByID(ctx context.Context, tenantID string, id string) (Artifact, error) {
	if err := ctx.Err(); err != nil {
		return Artifact{}, fmt.Errorf("repo.GetByID: %w", err)
	}
	r.mu.RLock()
	defer r.mu.RUnlock()

	art, ok := r.items[tenantID+":"+id]
	if !ok {
		return Artifact{}, fmt.Errorf("repo.GetByID: %w", ErrArtifactNotFound)
	}
	return art, nil
}

func (r *InMemoryArtifactRepo) ListByIDs(ctx context.Context, tenantID string, ids []string) ([]Artifact, error) {
	if err := ctx.Err(); err != nil {
		return nil, fmt.Errorf("repo.ListByIDs: %w", err)
	}
	r.mu.RLock()
	defer r.mu.RUnlock()

	result := make([]Artifact, 0, len(ids))
	for _, id := range ids {
		art, ok := r.items[tenantID+":"+id]
		if !ok {
			return nil, fmt.Errorf("repo.ListByIDs(%s): %w", id, ErrArtifactNotFound)
		}
		result = append(result, art)
	}
	return result, nil
}
EOF

cat << 'EOF' > internal/exporter/batch_exporter.go
package exporter

import (
	"context"
	"fmt"
	"os"
	"path/filepath"

	"golang.org/x/sync/errgroup"

	"example.com/artifact-exporter/internal/repository"
	"example.com/artifact-exporter/internal/storage"
)

const defaultMaxWorkers = 4

type ExportedFile struct {
	ArtifactID string `json:"artifact_id"`
	Path       string `json:"path"`
	Bytes      int    `json:"bytes"`
}

type BatchExporter struct {
	repo       repository.ArtifactRepository
	baseDir    string
	maxWorkers int
}

func NewBatchExporter(repo repository.ArtifactRepository, baseDir string, maxWorkers int) *BatchExporter {
	if maxWorkers <= 0 {
		maxWorkers = defaultMaxWorkers
	}
	return &BatchExporter{
		repo:       repo,
		baseDir:    baseDir,
		maxWorkers: maxWorkers,
	}
}

func (e *BatchExporter) ExportBatch(ctx context.Context, tenantID string, ids []string) ([]ExportedFile, error) {
	artifacts, err := e.repo.ListByIDs(ctx, tenantID, ids)
	if err != nil {
		return nil, fmt.Errorf("exporter.ExportBatch: %w", err)
	}

	results := make([]ExportedFile, len(artifacts))
	g, gctx := errgroup.WithContext(ctx)
	g.SetLimit(e.maxWorkers)

	for i, art := range artifacts {
		idx := i
		item := art
		g.Go(func() error {
			if err := gctx.Err(); err != nil {
				return fmt.Errorf("exporter.exportOne(%s): %w", item.ID, err)
			}
			exported, err := e.exportOne(gctx, tenantID, item)
			if err != nil {
				return err
			}
			results[idx] = exported
			return nil
		})
	}

	if err := g.Wait(); err != nil {
		return nil, fmt.Errorf("exporter.ExportBatch: %w", err)
	}
	return results, nil
}

func (e *BatchExporter) exportOne(ctx context.Context, tenantID string, art repository.Artifact) (ExportedFile, error) {
	if err := ctx.Err(); err != nil {
		return ExportedFile{}, fmt.Errorf("exporter.exportOne(%s): %w", art.ID, err)
	}

	destPath, err := storage.ResolveSafeExportPath(e.baseDir, tenantID, art.RelPath)
	if err != nil {
		return ExportedFile{}, fmt.Errorf("exporter.exportOne(%s): %w", art.ID, err)
	}

	if err := os.MkdirAll(filepath.Dir(destPath), 0o750); err != nil {
		return ExportedFile{}, fmt.Errorf("exporter.exportOne(%s): %w", art.ID, err)
	}

	tmpFile, err := os.CreateTemp(filepath.Dir(destPath), ".export-*.tmp")
	if err != nil {
		return ExportedFile{}, fmt.Errorf("exporter.exportOne(%s): %w", art.ID, err)
	}
	tmpPath := tmpFile.Name()
	committed := false
	defer func() {
		if !committed {
			_ = os.Remove(tmpPath)
		}
	}()

	if _, err := tmpFile.Write(art.Content); err != nil {
		_ = tmpFile.Close()
		return ExportedFile{}, fmt.Errorf("exporter.exportOne(%s): %w", art.ID, err)
	}
	if err := tmpFile.Close(); err != nil {
		return ExportedFile{}, fmt.Errorf("exporter.exportOne(%s): %w", art.ID, err)
	}
	if err := os.Rename(tmpPath, destPath); err != nil {
		return ExportedFile{}, fmt.Errorf("exporter.exportOne(%s): %w", art.ID, err)
	}
	committed = true

	return ExportedFile{
		ArtifactID: art.ID,
		Path:       destPath,
		Bytes:      len(art.Content),
	}, nil
}
EOF

cat << 'EOF' > internal/http/export_handler.go
package httpapi

import (
	"encoding/json"
	"errors"
	"net/http"

	"example.com/artifact-exporter/internal/exporter"
	"example.com/artifact-exporter/internal/repository"
	"example.com/artifact-exporter/internal/storage"
)

type ExportHandler struct {
	batch *exporter.BatchExporter
}

func NewExportHandler(batch *exporter.BatchExporter) *ExportHandler {
	return &ExportHandler{batch: batch}
}

type batchExportRequest struct {
	TenantID    string   `json:"tenant_id"`
	ArtifactIDs []string `json:"artifact_ids"`
}

func (h *ExportHandler) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}

	var req batchExportRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		http.Error(w, "invalid json payload", http.StatusBadRequest)
		return
	}
	if len(req.ArtifactIDs) == 0 {
		http.Error(w, "artifact_ids must not be empty", http.StatusBadRequest)
		return
	}

	files, err := h.batch.ExportBatch(r.Context(), req.TenantID, req.ArtifactIDs)
	if err != nil {
		switch {
		case errors.Is(err, storage.ErrPathTraversal), errors.Is(err, storage.ErrInvalidTenant):
			http.Error(w, "invalid export target path", http.StatusBadRequest)
		case errors.Is(err, repository.ErrArtifactNotFound):
			http.Error(w, "artifact not found", http.StatusNotFound)
		default:
			http.Error(w, "internal error", http.StatusInternalServerError)
		}
		return
	}

	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(http.StatusOK)
	_ = json.NewEncoder(w).Encode(map[string]any{
		"exported": files,
		"count":    len(files),
	})
}
EOF

cat << 'EOF' > internal/exporter/batch_exporter_test.go
package exporter_test

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"testing"

	"example.com/artifact-exporter/internal/exporter"
	"example.com/artifact-exporter/internal/repository"
	"example.com/artifact-exporter/internal/storage"
)

func TestBatchExporterWritesInsideTenantDir(t *testing.T) {
	baseDir := t.TempDir()
	repo := repository.NewInMemoryArtifactRepo([]repository.Artifact{
		{ID: "a1", TenantID: "acme", RelPath: "reports/q4.csv", Content: []byte("id,total\n1,100\n")},
		{ID: "a2", TenantID: "acme", RelPath: "reports/q4-summary.txt", Content: []byte("ok\n")},
	})

	svc := exporter.NewBatchExporter(repo, baseDir, 2)
	files, err := svc.ExportBatch(context.Background(), "acme", []string{"a1", "a2"})
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if len(files) != 2 {
		t.Fatalf("expected 2 exported files, got %d", len(files))
	}
	if _, err := os.Stat(filepath.Join(baseDir, "acme", "reports", "q4.csv")); err != nil {
		t.Fatalf("expected exported file to exist: %v", err)
	}
}

func TestBatchExporterRejectsPathTraversalAndSiblingPrefix(t *testing.T) {
	baseDir := t.TempDir()
	cases := []string{
		"../../etc/passwd",
		"../acme_other/secret.txt",
		"/tmp/outside.txt",
	}

	for _, badPath := range cases {
		repo := repository.NewInMemoryArtifactRepo([]repository.Artifact{
			{ID: "bad", TenantID: "acme", RelPath: badPath, Content: []byte("evil")},
		})
		svc := exporter.NewBatchExporter(repo, baseDir, 2)
		_, err := svc.ExportBatch(context.Background(), "acme", []string{"bad"})
		if !errors.Is(err, storage.ErrPathTraversal) {
			t.Fatalf("path %q: expected ErrPathTraversal, got %v", badPath, err)
		}
	}
}
EOF

git add .
git commit -q -m "feat(exporter): add bounded errgroup batch export with tenant path-traversal guard"

echo "REPO_DIR=$TARGET_DIR"
echo "BRANCH=$(git branch --show-current)"
echo "BASE=main"
echo "NOTE=Use mock_personal_memory_case6.md copied to a temp path via HUMAN_FIRST_PR_MEMORY_PATH"
