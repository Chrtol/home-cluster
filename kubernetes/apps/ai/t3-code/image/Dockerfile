FROM debian:trixie-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979 AS base

FROM base AS binaries
ARG T3_VERSION=0.1.16
ARG CODEX_VERSION=0.178.0
ARG GH_VERSION=2.108.0
ARG MISE_VERSION=2026.12.10
ADD --checksum=sha256:f1ba7ef3a640126cfdffd328e2ddbc3d634aa251189889f10b2242a481d413ca \
    https://github.com/pingdotgg/t3code/releases/download/v${T3_VERSION}/t3-${T3_VERSION}-linux-x64.tar.gz /tmp/t3.tar.gz
ADD --checksum=sha256:493626d618ba486c9322d273f475d28ab55d45301c4827f148b702a39377a84d \
    https://github.com/openai/codex/releases/download/rust-v${CODEX_VERSION}/codex-package-x86_64-unknown-linux-musl.tar.gz /tmp/codex.tar.gz
ADD --checksum=sha256:05e5e54d05d5babc491f7eae3173a55d73a17101c0391d0d9102b09578db1119 \
    https://github.com/jdx/mise/releases/download/v${MISE_VERSION}/mise-v${MISE_VERSION}-linux-x64.tar.gz /tmp/mise.tar.gz
ADD --checksum=sha256:09e70fd99387e52be0194131aafbac111d3404970ccc0a936f77654bba5f691e \
    https://github.com/cli/cli/releases/download/v${GH_VERSION}/gh_${GH_VERSION}_linux_amd64.tar.gz /tmp/gh.tar.gz
RUN mkdir /opt/t3 /opt/codex \
    && tar -xzf /tmp/t3.tar.gz --strip-components=1 -C /opt/t3 \
    && tar -xzf /tmp/codex.tar.gz -C /opt/codex \
    && tar -xzf /tmp/mise.tar.gz --strip-components=2 -C /usr/local/bin mise/bin/mise \
    && tar -xzf /tmp/gh.tar.gz --strip-components=2 -C /usr/local/bin gh_${GH_VERSION}_linux_amd64/bin/gh \
    && test -s /opt/codex/codex-package.json \
    && test -x /opt/codex/codex-path/rg \
    && /opt/codex/codex-resources/bwrap --version \
    && test "$(/opt/codex/bin/codex --version)" = "codex-cli ${CODEX_VERSION}" \
    && test "$(/opt/codex/bin/codex-exec-server --version)" = "codex-exec-server ${CODEX_VERSION}" \
    && /opt/codex/bin/codex-code-mode-host --help >/dev/null

FROM base
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl git libstdc++6 openssh-client procps ripgrep \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --uid 1000 --user-group --create-home --shell /bin/bash t3
COPY --from=binaries /opt/t3 /opt/t3
COPY --from=binaries /opt/codex /opt/codex
COPY --from=binaries /usr/local/bin/gh /usr/local/bin/mise /usr/local/bin/
COPY gitconfig /etc/gitconfig
COPY --chmod=755 start.sh /usr/local/bin/start-t3

ENV HOME=/home/t3 CODEX_HOME=/home/t3/.codex SHELL=/bin/bash
ENV PATH="/opt/t3:/opt/codex/bin:/opt/codex/codex-resources:/home/t3/.local/share/mise/shims:${PATH}:/home/t3/.local/bin"
# Debian resets PATH in /etc/profile for login shells.
RUN printf 'export PATH="%s"\n' "$PATH" > /etc/profile.d/t3.sh
ENV GIT_TERMINAL_PROMPT=0 GH_PROMPT_DISABLED=1 GH_NO_UPDATE_NOTIFIER=1
USER 1000:1000
WORKDIR /home/t3
EXPOSE 3773
CMD ["start-t3"]
