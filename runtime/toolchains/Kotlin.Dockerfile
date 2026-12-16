FROM eclipse-temurin:21-jdk-alpine@sha256:c07bb82e004a166b5d3d63b84ad70e2e822f228505e2e0c0b8dfdc2890d22f13
WORKDIR /opt
ADD --checksum=sha256:a623871f1cd9c938946948b70ef9170879f0758043885bbd30c32f024e511714 https://github.com/JetBrains/kotlin/releases/download/v2.2.21/kotlin-compiler-2.2.21.zip /opt/compiler.zip
# Invoke the JVM compiler directly. The upstream launcher requires Bash.
RUN jar xf compiler.zip && \
    printf '%s\n' '#!/bin/sh' 'exec java -Dkotlin.home=/opt/kotlinc -cp "/opt/kotlinc/lib/*" org.jetbrains.kotlin.cli.jvm.K2JVMCompiler "$@"' > /usr/local/bin/kotlinc && \
    chmod +x /usr/local/bin/kotlinc && kotlinc -version
