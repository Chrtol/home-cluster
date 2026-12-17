FROM debian:trixie-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0 AS base

FROM base AS binaries
ARG T3_VERSION=0.1.16
ARG CODEX_VERSION=0.178.0
ARG GH_VERSION=2.108.0
ADD --checksum=sha256:f1ba7ef3a640126cfdffd328e2ddbc3d634aa251189889f10b2242a481d413ca \
    https://github.com/pingdotgg/t3code/releases/download/v${T3_VERSION}/t3-${T3_VERSION}-linux-x64.tar.gz /tmp/t3.tar.gz
ADD --checksum=sha256:0509630fd2a65c6dd96b3bb6fdd7e3922c78899b324be86748f6fc3535b8705f \
    https://github.com/openai/codex/releases/download/rust-v${CODEX_VERSION}/codex-x86_64-unknown-linux-musl.tar.gz /tmp/codex.tar.gz
ADD --checksum=sha256:09e70fd99387e52be0194131aafbac111d3404970ccc0a936f77654bba5f691e \
    https://github.com/cli/cli/releases/download/v${GH_VERSION}/gh_${GH_VERSION}_linux_amd64.tar.gz /tmp/gh.tar.gz
RUN mkdir /opt/t3 \
    && tar -xzf /tmp/t3.tar.gz --strip-components=1 -C /opt/t3 \
    && tar -xzf /tmp/codex.tar.gz -C /tmp \
    && tar -xzf /tmp/gh.tar.gz --strip-components=2 -C /usr/local/bin gh_${GH_VERSION}_linux_amd64/bin/gh \
    && install -m 0755 /tmp/codex-x86_64-unknown-linux-musl /usr/local/bin/codex

FROM base
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl git libstdc++6 openssh-client procps ripgrep \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --uid 1000 --user-group --create-home --shell /bin/bash t3
COPY --from=binaries /opt/t3 /opt/t3
COPY --from=binaries /usr/local/bin/codex /usr/local/bin/codex
COPY --from=binaries /usr/local/bin/gh /usr/local/bin/gh
COPY gitconfig /etc/gitconfig

ENV HOME=/home/t3 CODEX_HOME=/home/t3/.codex SHELL=/bin/bash PATH="/opt/t3:${PATH}:/home/t3/.local/bin"
ENV GIT_TERMINAL_PROMPT=0 GH_PROMPT_DISABLED=1 GH_NO_UPDATE_NOTIFIER=1
USER 1000:1000
WORKDIR /home/t3
EXPOSE 3773
# Foreground serve prints a pairing token to stdout even without a TTY.
CMD ["sh", "-ec", "umask 077; mkdir -p projects; cd projects; exec t3 serve --host 0.0.0.0 --port 3773 >/dev/null"]
