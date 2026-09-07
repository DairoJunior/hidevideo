# Build image for the Go control plane.
#
# Separate from the repository-root Dockerfile, which builds the Python web/
# worker image: this one carries no Python, no CUDA and no model weights, so it
# stays in the tens of megabytes.

FROM golang:1.25-alpine AS build

WORKDIR /src

# Module files first so dependency download is a cacheable layer.
COPY go.mod go.sum ./
RUN go mod download

COPY cmd/ ./cmd/
COPY internal/ ./internal/

# Static build: the runtime stage has no libc to link against.
# -trimpath keeps build paths out of the binary.
ENV CGO_ENABLED=0
RUN go build -trimpath -ldflags="-s -w" -o /out/hidevideo-api ./cmd/hidevideo-api

# Run tests in the image build so a broken commit cannot produce a deployable
# artifact. Excludes the cross-language check, which needs the Python backend.
#
# Not piped into `tail`, as it was: a shell pipeline exits with the status of
# its *last* command, so `tail` returning 0 masked a failing `go test` and the
# build carried on to produce an image. The whole guarantee this line exists
# for was inoperative, and silently so — a suite that cannot fail the build is
# a suite nothing depends on.
RUN go test ./...

FROM gcr.io/distroless/static-debian12:nonroot

# Certificates come from the base image; needed for a managed Postgres over
# TLS (sslmode=verify-full) and for outbound HTTPS.
COPY --from=build /out/hidevideo-api /hidevideo-api

# Distroless nonroot is uid 65532. Nothing here writes to disk: uploads go
# straight to R2 and job state to Postgres.
USER nonroot:nonroot

EXPOSE 8080
ENTRYPOINT ["/hidevideo-api"]
