FROM debian:bookworm-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends openssh-server ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 --shell /usr/sbin/nologin onecbridge \
    && passwd -d onecbridge \
    && mkdir -p /run/sshd /home/onecbridge/.ssh /etc/ssh/hostkeys \
    && chown -R onecbridge:onecbridge /home/onecbridge/.ssh \
    && chmod 700 /home/onecbridge/.ssh

COPY sshd_config /etc/ssh/sshd_config
COPY entrypoint.sh /entrypoint.sh
RUN chmod 755 /entrypoint.sh

EXPOSE 22 18080
ENTRYPOINT ["/entrypoint.sh"]
