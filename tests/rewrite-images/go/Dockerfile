FROM golang:1.26-alpine@sha256:d8fb4fff81351d1107e8cf6e1e542e556dcb78bb55e70631c65813e4a4e685dd
WORKDIR /opt/seed
ENV GOSUMDB=sum.golang.org GOTOOLCHAIN=local
RUN go mod init rehearsal && go mod edit -require=github.com/lib/pq@v1.10.9 && go mod download github.com/lib/pq && go mod verify && cat go.sum
ENV GOPROXY=off CGO_ENABLED=0
RUN --network=none go build -o /dev/null github.com/lib/pq && go build net/http
RUN cp -R /root/.cache/go-build /opt/initial && chmod -R a+rX /opt/initial
