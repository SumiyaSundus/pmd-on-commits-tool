FROM python:3.11-slim

# Install common dependencies
RUN apt-get update && apt-get install -y git default-jdk curl unzip && rm -rf /var/lib/apt/lists/*

# Download PMD (latest stable release URL may change; this tries to fetch a release at build time)
RUN curl -L -o /tmp/pmd.zip https://github.com/pmd/pmd/releases/latest/download/pmd-bin.zip \
    && unzip /tmp/pmd.zip -d /opt/ \
    && rm /tmp/pmd.zip

ENV PMD_HOME=/opt/pmd-bin-*
ENV PATH=$PATH:$PMD_HOME/bin

WORKDIR /workspace
COPY . /workspace

RUN pip install --no-cache-dir -r requirements.txt

ENTRYPOINT [ "python", "main.py" ]
