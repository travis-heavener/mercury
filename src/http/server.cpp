#include "server.hpp"

#include <algorithm>
#include <charconv>
#include <chrono>
#include <iostream>

#include "../conf/conf.hpp"
#include "../logs/logger.hpp"
#include "../util/metrics/metrics.hpp"
#include "../util/system/ratelimit.hpp"

#include "fastcgi/client.hpp"
#include "telemetry/benchmark_trace.hpp"
#include "telemetry/stats.hpp"
#include "version/handler_1_1.hpp"
#include "version/handler_1_0.hpp"
#include "version/handler_0_9.hpp"


#ifdef _WIN32
    #define close closesocket
#endif

namespace http {

    Server::Server(const port_t port, const bool useTLS) : port(port),
        threadPool(), useTLS(useTLS) {};

    Server::~Server() {
        kill();
    }

    // Stop accepting clients, drain workers, then release shared TLS state
    void Server::kill() {
        // Make repeated shutdown requests harmless
        if (isExiting.exchange(true)) return;

        // Wake idle poller before shutting down tracked sockets
        {
            std::lock_guard lock(idleMutex);
            if (idleWakeSocket != SOCKET_UNSET) wakeIdlePoller();
        }

        // Notify and wake pending FastCGI resolver waiters immediately
        fastcgi::notifyResolverShutdown();

        // Remove the listener from service before closing its descriptor
        const int listener = sock.exchange(SOCKET_UNSET);
        if (listener != SOCKET_UNSET) {
            #ifdef _WIN32
                shutdown(listener, SD_BOTH);
            #else
                shutdown(listener, SHUT_RDWR);
            #endif
            closeSocket(listener);
        }

        // Wake blocked readers without closing descriptors still owned by workers.
        {
            std::unique_lock lock(clientsMutex);
            for (const int client : clientSocks) {
                #ifdef _WIN32
                    shutdown(client, SD_BOTH);
                #else
                    shutdown(client, SHUT_RDWR);
                #endif
            }
        }
        // Drain parked connections before stopping workers and freeing TLS context
        if (idleThread.joinable()) idleThread.join();
        if (idleWakeSocket != SOCKET_UNSET) close(idleWakeSocket);
        threadPool.stop();
        if (useTLS && pSSL_CTX != nullptr) {
            SSL_CTX_free(pSSL_CTX);
            pSSL_CTX = nullptr;
        }
    }

    int Server::bindSocket() {
        // Open the socket
        #ifdef SOCK_CLOEXEC
            this->sock = socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC, IPPROTO_TCP);
        #else
            this->sock = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
        #endif

        if (this->sock < 0) {
            ERROR_LOG << "Failed to open socket (" << *this << ") on port " << this->port << std::endl;
            return SOCKET_FAILURE;
        }

        // Init socket opts
        const int optFlag = 1;
        bindSocketOpt(this, this->sock, SOL_SOCKET, SO_REUSEADDR, optFlag, true);
        bindSocketOpt(this, this->sock, IPPROTO_TCP, TCP_NODELAY, optFlag, true);

        #if __linux__
            bindSocketOpt(this, this->sock, SOL_SOCKET, SO_REUSEPORT, optFlag, true);
        #endif

        // Bind the host address
        struct sockaddr_in addr;
        addr.sin_family = AF_INET;
        addr.sin_port = htons(this->port);
        memcpy(&addr.sin_addr, conf::BIND_ADDR_IPV4->bytes, 4);

        if (::bind(this->sock.load(), (const struct sockaddr*)&addr, sizeof(addr)) < 0) {
            #ifdef _WIN32
                int lastErrno = WSAGetLastError();
            #else
                int lastErrno = errno;
            #endif

            ERROR_LOG << "Failed to bind socket (" << *this << "), errno: "
                << lastErrno
                << (lastErrno == 13 ? ", do you have elevated permissions (e.g. sudo, doas)?" : "") // Improve log for errno 13 (needs elevated permissions)
                << std::endl;

            // Improve log for errno 13 (needs elevated permissions)
            if (lastErrno == 13)
                std::cerr << "Failed to bind socket (" << *this << "), errno: " << lastErrno << ", do you have elevated permissions (e.g. sudo, doas)?" << std::endl;
            return BIND_FAILURE;
        }

        return 0;
    }

    // Initialize the socket
    int Server::init() {
        // Bind socket
        const int bindStatus = this->bindSocket();
        if (bindStatus != 0) return bindStatus;

        // Listen to socket
        if (listen(this->sock, conf::MAX_REQUEST_BACKLOG) < 0) {
            #ifdef _WIN32
                int lastErrno = WSAGetLastError();
            #else
                int lastErrno = errno;
            #endif

            ERROR_LOG << "Failed to listen to socket (" << *this << "), errno: " << lastErrno << std::endl;
            return LISTEN_FAILURE;
        }

        // Init TLS
        if (this->useTLS) {
            if ((this->pSSL_CTX = initTLSContext()) == nullptr) {
                ERROR_LOG << "Failed to init an SSL context (" << *this << ")." << std::endl;
                return BIND_FAILURE;
            }
        }

        if (!conf::DISABLE_LOGS) {
            if (conf::ACCESS_LOG_FORMAT == LOG_FORMAT_JSON) {
                std::ostringstream message;
                message << "Listening on port " << this->port << " (" << *this << ").";
                logJsonListen(this->port, this->isIPv4(), this->useTLS, message.str());
            } else {
                ACCESS_LOG << "Listening on port " << this->port << " (" << *this << ")." << std::endl;
            }
        }
        return 0;
    }

    ssize_t Server::readClientSock(char* readBuffer, const int client, SSL* pSSL) {
        ssize_t n;
        if (this->useTLS)
            n = SSL_read(pSSL, readBuffer, conf::REQUEST_BUFFER_SIZE);
        else
            n = recv(client, readBuffer, conf::REQUEST_BUFFER_SIZE, 0);

        if (n > 0) {
            ServerStats::getInstance().recordBytesRead(static_cast<size_t>(n));
            if (conf::IS_METRICS_ENABLED)
                util::MetricsRegistry::getInstance().recordBytesRead(static_cast<size_t>(n));
        }
        return n;
    }

    ssize_t Server::writeClientSock(const int client, SSL* pSSL, const char* resBuffer, const size_t n) {
        ssize_t status;
        if (this->useTLS) {
            status = SSL_write(pSSL, resBuffer, n);
            if (status <= 0) {
                const int err = SSL_get_error(pSSL, static_cast<int>(status));
                if (err == SSL_ERROR_WANT_WRITE || err == SSL_ERROR_WANT_READ) {
                    struct pollfd pfd{};
                    pfd.fd = client;
                    pfd.events = (err == SSL_ERROR_WANT_WRITE ? POLLOUT : POLLIN);
                    pfd.revents = 0;
                    if (poll(&pfd, 1, conf::KEEP_ALIVE_TIMEOUT * 1000) > 0)
                        status = SSL_write(pSSL, resBuffer, n);
                }
            }
        } else {
            #ifndef _WIN32
                status = send(client, resBuffer, n, MSG_NOSIGNAL);
                if (status < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) {
                    struct pollfd pfd{};
                    pfd.fd = client;
                    pfd.events = POLLOUT;
                    pfd.revents = 0;
                    if (poll(&pfd, 1, conf::KEEP_ALIVE_TIMEOUT * 1000) > 0)
                        status = send(client, resBuffer, n, MSG_NOSIGNAL);
                }
            #else
                status = send(client, resBuffer, n, 0);
                if (status < 0 && (WSAGetLastError() == WSAEWOULDBLOCK)) {
                    struct pollfd pfd{};
                    pfd.fd = client;
                    pfd.events = POLLOUT;
                    pfd.revents = 0;
                    if (poll(&pfd, 1, conf::KEEP_ALIVE_TIMEOUT * 1000) > 0)
                        status = send(client, resBuffer, n, 0);
                }
            #endif
        }
        if (status > 0) {
            ServerStats::getInstance().recordBytesSent(static_cast<size_t>(status));
            if (conf::IS_METRICS_ENABLED)
                util::MetricsRegistry::getInstance().recordBytesSent(static_cast<size_t>(status));
        }
        return (status <= 0) ? -1 : status;
    }

    int Server::closeSocket(const int sock) {
        #ifdef _WIN32
            shutdown(sock, SD_BOTH);
        #endif
        return close(sock);
    }

    int Server::closeClientSocket(const int sock, SSL* pSSL) {
        ServerStats::flush();
        this->untrackClient(sock);
        if (this->useTLS && pSSL != nullptr) SSL_free(pSSL); // Cleanup TLS
        return this->closeSocket(sock);
    }

    void Server::extractClientIP(struct sockaddr_storage& clientAddr, char* clientIPStr) const {
        void* addrPtr = nullptr;
        int afType = ((struct sockaddr*)&clientAddr)->sa_family;

        if (afType == AF_INET6)
            addrPtr = &(((struct sockaddr_in6*)&clientAddr)->sin6_addr);
        else
            addrPtr = &(((struct sockaddr_in*)&clientAddr)->sin_addr);

        #ifdef _WIN32
            if (afType == AF_INET)
                strcpy(clientIPStr, inet_ntoa(*(struct in_addr*)addrPtr));
            else
                inet_ntop(AF_INET6, addrPtr, clientIPStr, INET6_ADDRSTRLEN);
        #else
            inet_ntop(afType, addrPtr, clientIPStr, afType == AF_INET6 ? INET6_ADDRSTRLEN : INET_ADDRSTRLEN);
        #endif
    }

    ssize_t Server::waitForClientData(struct pollfd& pfd, const int timeoutMS) {
        pfd.events = POLLIN;
        pfd.revents = 0;
        return poll(&pfd, 1, timeoutMS);
    }

    // Toggle socket blocking state across platforms
    static bool setSocketBlocking(const int sock, const bool blocking) {
        #ifdef _WIN32
            u_long mode = blocking ? 0 : 1;
            return ioctlsocket(sock, FIONBIO, &mode) == 0;
        #else
            const int flags = fcntl(sock, F_GETFL, 0);
            if (flags < 0) return false;
            return fcntl(sock, F_SETFL, blocking ? (flags & ~O_NONBLOCK) : (flags | O_NONBLOCK)) >= 0;
        #endif
    }

    // Configure socket read and write timeouts
    static void setSocketTimeout(const int sock, const int timeoutSec) {
        #ifdef _WIN32
            const DWORD timeoutMs = static_cast<DWORD>(timeoutSec) * 1000;
            setsockopt(sock, SOL_SOCKET, SO_RCVTIMEO, reinterpret_cast<const char*>(&timeoutMs), sizeof(timeoutMs));
            setsockopt(sock, SOL_SOCKET, SO_SNDTIMEO, reinterpret_cast<const char*>(&timeoutMs), sizeof(timeoutMs));
        #else
            struct timeval tv{};
            tv.tv_sec = timeoutSec;
            tv.tv_usec = 0;
            setsockopt(sock, SOL_SOCKET, SO_RCVTIMEO, reinterpret_cast<const char*>(&tv), sizeof(tv));
            setsockopt(sock, SOL_SOCKET, SO_SNDTIMEO, reinterpret_cast<const char*>(&tv), sizeof(tv));
        #endif
    }

    // Stream sanitized paths without heap allocations or temporary string copies
    struct SanitizedLogPath {
        std::string_view path;

        friend std::ostream& operator<<(std::ostream& os, const SanitizedLogPath& sp) {
            constexpr char HEX[] = "0123456789ABCDEF";
            size_t start = 0;
            for (size_t i = 0; i < sp.path.size(); ++i) {
                const unsigned char c = static_cast<unsigned char>(sp.path[i]);
                if (c < 32 || c >= 127) {
                    if (i > start) os.write(sp.path.data() + start, i - start);
                    os << "\\x" << HEX[c >> 4] << HEX[c & 0x0F];
                    start = i + 1;
                }
            }
            if (start < sp.path.size()) {
                os.write(sp.path.data() + start, sp.path.size() - start);
            }
            return os;
        }
    };

    // Complete TLS handshake w/ deadline to prevent stalling worker threads
    bool Server::acceptTLS(SSL* pSSL, const int client, const int timeoutMS) {
        if (!setSocketBlocking(client, false)) return false;

        const auto deadline = std::chrono::steady_clock::now() + std::chrono::milliseconds(timeoutMS);
        bool success = false;

        while (!this->isExiting) {
            const int rv = SSL_accept(pSSL);
            if (rv > 0) {
                success = true;
                break;
            }

            const int err = SSL_get_error(pSSL, rv);
            if (err != SSL_ERROR_WANT_READ && err != SSL_ERROR_WANT_WRITE)
                break;

            const auto now = std::chrono::steady_clock::now();
            if (now >= deadline) break;

            const int remMS = static_cast<int>(std::chrono::duration_cast<std::chrono::milliseconds>(deadline - now).count());
            struct pollfd pfd{};
            pfd.fd = client;
            pfd.events = (err == SSL_ERROR_WANT_READ ? POLLIN : POLLOUT);
            pfd.revents = 0;

            const int polled = poll(&pfd, 1, std::min(remMS, 1000));
            if (polled < 0) break;
        }

        setSocketBlocking(client, true);
        return success;
    }

    // Register clients under the same lock used by shutdown
    bool Server::trackClient(const int client) {
        std::unique_lock lock(clientsMutex);
        if (isExiting) return false;
        this->clientSocks.insert(client);
        if (conf::IS_METRICS_ENABLED)
            util::MetricsRegistry::getInstance().recordConnectionOpened();
        return true;
    }

    // Remove a client before its worker closes the socket
    void Server::untrackClient(const int client) {
        std::unique_lock lock(clientsMutex);
        this->clientSocks.erase(client);
        if (conf::IS_METRICS_ENABLED)
            util::MetricsRegistry::getInstance().recordConnectionClosed();
    }

    int Server::acceptConnection(struct sockaddr_storage& clientAddr, socklen_t& clientLen) {
        // Snapshot the listener once so a concurrent shutdown cannot change it mid-call
        const int listener = sock.load();
        if (listener == SOCKET_UNSET) return -1;

        // Poll acceptance periodically so shutdown can end the loop
        fd_set fds;
        FD_ZERO(&fds);
        #ifdef _WIN32
            FD_SET(static_cast<SOCKET>(listener), &fds);
        #else
            FD_SET(listener, &fds);
        #endif

        struct timeval tv;
        tv.tv_sec = 0;
        tv.tv_usec = 250000; // 250ms polling timeout

        int rv = select(listener + 1, &fds, nullptr, nullptr, &tv);
        if (rv <= 0) return -1; // Timeout or error

        // Accept the ready client and return its peer address
        #if defined(__linux__) && defined(SOCK_CLOEXEC)
            const int client = accept4(listener, (struct sockaddr*)&clientAddr, &clientLen, SOCK_CLOEXEC);
            if (client < 0 && (errno == ENOSYS || errno == EINVAL))
                return accept(listener, (struct sockaddr*)&clientAddr, &clientLen);
            return client;
        #else
            return accept(listener, (struct sockaddr*)&clientAddr, &clientLen);
        #endif
    }

    void Server::acceptLoop() {
        const bool traceConnections = BenchmarkTrace::enabled() && !useTLS;
        while (!this->isExiting) {
            struct sockaddr_storage clientAddr;
            socklen_t clientLen = sizeof(clientAddr);
            char clientIPStr[INET6_ADDRSTRLEN];

            // Prune expired queued connection tasks
            try {
                this->threadPool.pruneExpired();
            } catch (const std::exception& e) {
                ERROR_LOG << "Failed to prune expired tasks: " << e.what() << std::endl;
            }

            // Accept connections
            const int client = this->acceptConnection(clientAddr, clientLen);
            if (client < 0) continue;

            std::shared_ptr<BenchmarkTrace> pTrace;
            if (traceConnections && clientAddr.ss_family == AF_INET) {
                const auto& peer = reinterpret_cast<const struct sockaddr_in&>(clientAddr);
                if (peer.sin_addr.s_addr == htonl(INADDR_LOOPBACK)) {
                    try {
                        pTrace = BenchmarkTrace::accept(ntohs(peer.sin_port));
                    } catch (const std::exception& e) {
                        std::fprintf(stderr, "benchmark_server trace setup failed: %s\n", e.what());
                    }
                }
            }

            // Track the socket before queueing it so shutdown can wake pending clients
            if (!this->trackClient(client)) {
                if (pTrace) pTrace->closed();
                closeSocket(client);
                continue;
            }

            // Apply read and write deadlines to prevent slow clients from stalling worker threads
            setSocketTimeout(client, conf::KEEP_ALIVE_TIMEOUT);

            this->extractClientIP(clientAddr, clientIPStr); // Read client IP

            // Queue first request with existing accept deadline
            std::shared_ptr<Connection> pConnection;
            try {
                pConnection = std::make_shared<Connection>(Connection{
                    .client = client,
                    .ip = clientIPStr,
                    .pTrace = pTrace,
                    .requestsLeft = conf::MAX_KEEP_ALIVE_REQUESTS
                });
            } catch (const std::exception& e) {
                ERROR_LOG << "Failed to allocate client state: " << e.what() << std::endl;
                if (pTrace) pTrace->closed();
                closeClientSocket(client, nullptr);
                continue;
            }
            queueConnection(pConnection);
        }
    }

    // Used to dispatch accepted or ready connections and close rejected sockets
    void Server::queueConnection(const std::shared_ptr<Connection>& pConnection) {
        const auto timeout = std::chrono::seconds(conf::KEEP_ALIVE_TIMEOUT);
        const auto remaining = pConnection->deadline == Clock::time_point{}
            ? timeout
            : std::chrono::ceil<std::chrono::milliseconds>(pConnection->deadline - Clock::now());
        if (!isExiting && remaining.count() > 0) {
            try {
                auto pSelf = shared_from_this();
                if (pConnection->pTrace && pConnection->deadline != Clock::time_point{})
                    pConnection->pTrace->queued();
                if (threadPool.enqueue(
                        [pSelf, pConnection] { pSelf->handleReqs(pConnection); },
                        [pSelf, pConnection] { pSelf->closeConnection(*pConnection); },
                        remaining))
                    return;
            } catch (const std::exception& e) {
                ERROR_LOG << "Failed to queue client: " << e.what() << std::endl;
            }
        }
        closeConnection(*pConnection);
    }

    // Used to release TLS state and close tracked socket
    void Server::closeConnection(Connection& connection) {
        if (connection.pTrace) connection.pTrace->closed();
        closeClientSocket(connection.client, connection.pSSL.release());
    }

    // Bind loopback datagram socket to wake poll on Winsock and POSIX
    bool Server::startIdlePoller() {
        const int wakeSocket = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
        if (wakeSocket == SOCKET_UNSET) return false;

        struct sockaddr_in addr{};
        addr.sin_family      = AF_INET;
        addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
        socklen_t len = sizeof(addr);
        auto* pAddr = reinterpret_cast<struct sockaddr*>(&addr);
        if (bind(wakeSocket, pAddr, len) != 0 || getsockname(wakeSocket, pAddr, &len) != 0 ||
            connect(wakeSocket, pAddr, len) != 0 || !setSocketBlocking(wakeSocket, false)) {
            close(wakeSocket);
            return false;
        }

        idleWakeSocket = wakeSocket;
        try {
            idleThread = std::thread([this] { pollIdleConnections(); });
        } catch (...) {
            close(idleWakeSocket);
            idleWakeSocket = SOCKET_UNSET;
            throw;
        }
        return true;
    }

    // Used to interrupt poll when idle connections arrive or shutdown begins
    void Server::wakeIdlePoller() {
        const char signal = 0;
        send(idleWakeSocket, &signal, 1, 0);
    }

    // Transfer socket to idle poller and enforce parked connection limit
    bool Server::parkConnection(const std::shared_ptr<Connection>& pConnection) {
        std::unique_lock lock(idleMutex);
        if (isExiting || idlePollerFailed) return false;
        if (parkedCount.load(std::memory_order_relaxed) >= conf::MAX_REQUEST_BACKLOG) {
            lock.unlock();
            closeConnection(*pConnection);
            return true;
        }

        if (idleWakeSocket == SOCKET_UNSET && !startIdlePoller()) return false;

        // Push new connection
        const bool wake = incomingIdle.empty();
        incomingIdle.push_back(pConnection);
        parkedCount.fetch_add(1, std::memory_order_relaxed);

        if (pConnection->pTrace) pConnection->pTrace->idle();
        if (wake) wakeIdlePoller();
        return true;
    }

    // Poll parked connections together and hand ready sockets back to workers
    void Server::pollIdleConnections() {
        std::vector<std::shared_ptr<Connection>> parked;
        std::vector<struct pollfd> pollFDs;
        while (!isExiting) {
            auto deadline = Clock::now() + std::chrono::milliseconds(250);
            try {
                // Atomically push new incoming idle connections
                {
                    std::lock_guard lock(idleMutex);
                    parked.insert(parked.end(), incomingIdle.begin(), incomingIdle.end());
                    incomingIdle.clear();
                }

                pollFDs.clear();
                pollFDs.reserve(parked.size() + 1);
                pollFDs.push_back({static_cast<decltype(pollfd::fd)>(idleWakeSocket), POLLIN, 0});
                for (const auto& pConnection : parked) {
                    pollFDs.push_back({static_cast<decltype(pollfd::fd)>(pConnection->client), POLLIN, 0});
                    deadline = std::min(deadline, pConnection->deadline);
                }
            } catch (const std::exception& e) {
                ERROR_LOG << "Idle connection poller setup failed: " << e.what() << std::endl;
                break;
            }

            // Round remaining wait up to milliseconds and poll immediately if deadline passed
            const auto remaining = std::chrono::ceil<std::chrono::milliseconds>(deadline - Clock::now()).count();
            const int ready = poll(
                pollFDs.data(),
                static_cast<unsigned int>(pollFDs.size()),
                remaining > 0 ? static_cast<int>(remaining) : 0
            );
            if (isExiting) break;

            #ifndef _WIN32
                if (ready < 0 && errno == EINTR) continue;
            #endif
            if (ready < 0 || (pollFDs.front().revents & (POLLERR | POLLHUP | POLLNVAL))) {
                ERROR_LOG << "Idle connection poller failed" << std::endl;
                break;
            }
            if (pollFDs.front().revents & POLLIN) {
                char signals[32];
                while (recv(idleWakeSocket, signals, sizeof(signals), 0) > 0) {}
            }

            // Expire or dispatch ready sockets and compact remaining poll entries
            const auto now = Clock::now();
            size_t kept = 0;
            for (size_t i = 0; i < parked.size(); ++i) {
                const auto events = pollFDs[i + 1].revents;
                if (now >= parked[i]->deadline || (events && !(events & POLLIN))) {
                    parkedCount.fetch_sub(1, std::memory_order_relaxed);
                    closeConnection(*parked[i]);
                } else if (events & POLLIN) {
                    parkedCount.fetch_sub(1, std::memory_order_relaxed);
                    queueConnection(parked[i]);
                } else {
                    if (kept != i) parked[kept] = std::move(parked[i]);
                    ++kept;
                }
            }
            parked.resize(kept);
        }

        // Close parked sockets and refuse further handoffs
        for (const auto& pConnection : parked)
            closeConnection(*pConnection);

        std::lock_guard lock(idleMutex);
        idlePollerFailed = true;

        // Close incoming idle connections
        for (const auto& pConnection : incomingIdle)
            closeConnection(*pConnection);
        incomingIdle.clear();
        parkedCount.store(0, std::memory_order_relaxed);
    }

    // Handle all requests on one connection, retaining any pipelined bytes
    void Server::handleReqs(const std::shared_ptr<Connection>& pConnection) {
        const int client = pConnection->client;
        const auto& clientIPStr = pConnection->ip;
        const auto& pTrace = pConnection->pTrace;
        try {
            if (pTrace) pTrace->workerStarted();
            // Skip clients that were queued before shutdown began
            if (isExiting) throw http::Exception();

            // Apply read and write deadlines to prevent slow clients from stalling worker threads
            setSocketTimeout(client, conf::KEEP_ALIVE_TIMEOUT);

            // Complete the TLS handshake w/ timeout before reading HTTP data
            if (useTLS && !pConnection->pSSL) {
                pConnection->pSSL.reset(SSL_new(pSSL_CTX));
                if (!pConnection->pSSL) throw http::Exception();
                SSL_set_fd(pConnection->pSSL.get(), client);
                if (!this->acceptTLS(pConnection->pSSL.get(), client, conf::KEEP_ALIVE_TIMEOUT * 1000))
                    throw http::Exception();
            }
            SSL* pSSL = pConnection->pSSL.get();

            // Keep unread data across requests; one read may contain several requests
            std::vector<char> readBuffer(conf::REQUEST_BUFFER_SIZE);
            std::string pending;
            std::chrono::steady_clock::time_point requestStartTime;
            const bool trackLatency = (conf::IS_METRICS_ENABLED && conf::IS_METRICS_TRACK_LATENCY_ENABLED) ||
                (!conf::DISABLE_LOGS && conf::ACCESS_LOG_FORMAT == LOG_FORMAT_JSON);
            auto& requestsLeft = pConnection->requestsLeft;
            headers_map_t reqHeaders;

            // Pass socket writes to Response, which retries partial writes
            size_t bytesSent = 0;
            bool firstWriteAttempted = false;
            std::function<ssize_t(const char*, const size_t)> sendFunc = [&](const char* data, size_t size) {
                const bool firstWrite = pTrace && !firstWriteAttempted;
                if (firstWrite) {
                    firstWriteAttempted = true;
                    pTrace->writingHeaders();
                }
                const ssize_t written = writeClientSock(client, pSSL, data, size);
                if (firstWrite && written > 0) pTrace->firstBytesSent();
                if (written > 0) bytesSent += static_cast<size_t>(written);
                return written;
            };

            // Send complete buffer, retrying partial socket writes
            auto sendAll = [&](std::string_view sv) -> bool {
                size_t sent = 0;
                while (sent < sv.size()) {
                    const ssize_t n = sendFunc(sv.data() + sent, sv.size() - sent);
                    if (n <= 0 || static_cast<size_t>(n) > sv.size() - sent) return false;
                    sent += static_cast<size_t>(n);
                }
                return true;
            };

            // Append the next available block without discarding buffered request data
            auto readMore = [&](const int timeoutMs = conf::KEEP_ALIVE_TIMEOUT * 1000) -> bool {
                if (isExiting || timeoutMs <= 0) return false;

                const auto readDeadline = std::chrono::steady_clock::now() + std::chrono::milliseconds(timeoutMs);

                // Enforce non-blocking socket mode to prevent partial TLS records from stalling
                setSocketBlocking(client, false);

                while (!isExiting) {
                    if (useTLS) {
                        const ssize_t n = SSL_read(pSSL, readBuffer.data(), conf::REQUEST_BUFFER_SIZE);
                        if (n > 0) {
                            // Start latency clock when first request bytes arrive
                            if (trackLatency && pending.empty()) requestStartTime = std::chrono::steady_clock::now();
                            ServerStats::getInstance().recordBytesRead(static_cast<size_t>(n));
                            if (conf::IS_METRICS_ENABLED)
                                util::MetricsRegistry::getInstance().recordBytesRead(static_cast<size_t>(n));
                            pending.append(readBuffer.data(), static_cast<size_t>(n));
                            return true;
                        }

                        const int err = SSL_get_error(pSSL, static_cast<int>(n));
                        if (err != SSL_ERROR_WANT_READ && err != SSL_ERROR_WANT_WRITE)
                            return false;

                        const auto now = std::chrono::steady_clock::now();
                        if (now >= readDeadline) return false;

                        const int remMs = static_cast<int>(std::chrono::duration_cast<std::chrono::milliseconds>(readDeadline - now).count());
                        struct pollfd pfd{};
                        pfd.fd = client;
                        pfd.events = (err == SSL_ERROR_WANT_READ ? POLLIN : POLLOUT);
                        pfd.revents = 0;

                        const int ready = poll(&pfd, 1, remMs);
                        if (ready <= 0) return false;
                    } else {
                        struct pollfd pfd{};
                        pfd.fd = client;
                        pfd.events = POLLIN;
                        pfd.revents = 0;

                        const auto now = std::chrono::steady_clock::now();
                        if (now >= readDeadline) return false;

                        const int remMs = static_cast<int>(std::chrono::duration_cast<std::chrono::milliseconds>(readDeadline - now).count());
                        const int ready = poll(&pfd, 1, remMs);
                        if (ready <= 0 || !(pfd.revents & POLLIN)) return false;

                        const ssize_t n = recv(client, readBuffer.data(), conf::REQUEST_BUFFER_SIZE, 0);
                        if (n <= 0) return false;
                        // Exclude idle time before first request bytes arrive
                        if (trackLatency && pending.empty()) requestStartTime = std::chrono::steady_clock::now();
                        ServerStats::getInstance().recordBytesRead(static_cast<size_t>(n));
                        if (conf::IS_METRICS_ENABLED)
                            util::MetricsRegistry::getInstance().recordBytesRead(static_cast<size_t>(n));
                        pending.append(readBuffer.data(), static_cast<size_t>(n));
                        return true;
                    }
                }
                return false;
            };

            // Reject framing errors before constructing a Request or reading its body
            auto reject = [&](const int status) {
                setSocketBlocking(client, true);
                Response response(pending.find("HTTP/1.0") < pending.find("\r\n") ? "HTTP/1.0" : "HTTP/1.1");
                response.setStatus(status);
                response.setHeader("Connection", "close");
                response.setHeader("Content-Length", "0");
                response.streamBody(false, true, sendFunc);
                ServerStats::getInstance().recordRequest();
                ServerStats::getInstance().recordStatusCode(status);

                // Update metrics
                if (conf::IS_METRICS_ENABLED) {
                    const size_t methodEnd = pending.find(' ');
                    const auto method = methodEnd != std::string::npos ? util::stringToMetricMethod(std::string_view(pending.data(), methodEnd)) : util::MetricMethod::Other;
                    util::MetricsRegistry::getInstance().recordRequest(method);
                    util::MetricsRegistry::getInstance().recordStatus(status);
                    util::MetricsRegistry::getInstance().recordHandler(util::MetricHandler::Static);
                    util::MetricsRegistry::getInstance().recordCompletedRequest(method, status, util::MetricHandler::Static);
                    if (conf::IS_METRICS_TRACK_LATENCY_ENABLED && requestStartTime != std::chrono::steady_clock::time_point{}) {
                        const auto requestEndTime = std::chrono::steady_clock::now();
                        const double durationSec = std::chrono::duration<double>(requestEndTime - requestStartTime).count();
                        util::MetricsRegistry::getInstance().recordRequestDuration(durationSec);
                    }
                }
            };

            // Process requests until the connection limit, shutdown, or an error
            while (requestsLeft > 0 && !isExiting) {
                bytesSent = 0;
                firstWriteAttempted = false;
                if (pTrace) pTrace->readHeaders();
                // Start buffered requests immediately without waiting for another read
                if (trackLatency) requestStartTime = std::chrono::steady_clock::now();
                size_t headerEnd;
                bool lineTooLong = false, isSimpleRequest = false;
                constexpr size_t maxHeaderBytes = 64 * 1024;

                // Overall deadline for receiving complete request headers
                const auto headerDeadline = pConnection->deadline == Clock::time_point{}
                    ? Clock::now() + std::chrono::seconds(conf::KEEP_ALIVE_TIMEOUT)
                    : pConnection->deadline;
                pConnection->deadline = {};

                // Read the complete header block, checking limits after every append
                while (true) {
                    const size_t lineEnd = pending.find("\r\n");
                    lineTooLong = (lineEnd == std::string::npos ? pending.size() : lineEnd) > conf::MAX_REQUEST_LINE_LENGTH;
                    headerEnd = pending.find("\r\n\r\n");

                    // HTTP/0.9 consists of one line with no protocol token or headers
                    // Recognize it even when disabled so genResponse can return 505
                    if (lineEnd != std::string::npos) {
                        const size_t firstSpace = pending.find(' ');
                        isSimpleRequest = firstSpace < lineEnd && pending.find(' ', firstSpace + 1) > lineEnd;
                        if (isSimpleRequest) headerEnd = lineEnd;
                    }

                    // Stop buffering once a complete request header or a limit is found
                    if (lineTooLong || headerEnd != std::string::npos || pending.size() > maxHeaderBytes) break;

                    const auto now = std::chrono::steady_clock::now();
                    if (now >= headerDeadline) throw http::Exception();
                    const auto remainingMs = std::chrono::duration_cast<std::chrono::milliseconds>(headerDeadline - now).count();
                    if (!readMore(static_cast<int>(remainingMs))) throw http::Exception();
                }

                // Report oversized request lines separately from oversized headers
                if (lineTooLong) {
                    reject(414);
                    break;
                }
                if (headerEnd == std::string::npos || headerEnd + (isSimpleRequest ? 2 : 4) > maxHeaderBytes) {
                    reject(431);
                    break;
                }

                // Parse HTTP/1.x headers; simple HTTP/0.9 requests have no header block
                reqHeaders.clear();
                if (!isSimpleRequest) {
                    try {
                        loadEarlyHeaders(reqHeaders, pending);
                    } catch (http::Exception&) {
                        reject(400);
                        break;
                    }
                }

                if (pTrace) {
                    unsigned long long id = 0;
                    const auto header = reqHeaders.find("X-MERCURY-BENCHMARK-ID");
                    if (header != reqHeaders.end()) {
                        const auto* pEnd = header->second.data() + header->second.size();
                        const auto parsed = std::from_chars(header->second.data(), pEnd, id);
                        if (parsed.ec != std::errc{} || parsed.ptr != pEnd) id = 0;
                    }
                    pTrace->headersRead(id);
                }

                // Reject unsupported transfer coding and malformed Content-Length
                // Otherwise chunk data could be interpreted as a subsequent request
                size_t contentLength = 0;
                if (reqHeaders.contains("TRANSFER-ENCODING") ||
                    (reqHeaders.contains("CONTENT-LENGTH") && !parseUnsignedDecimal(reqHeaders["CONTENT-LENGTH"], contentLength))) {
                    reject(400);
                    break;
                }

                // Enforce the body limit before waiting for the declared payload
                if (contentLength > conf::MAX_REQUEST_BODY) {
                    reject(413);
                    break;
                }

                // Wait for this body only; extra bytes belong to the next request
                const size_t headerSize = headerEnd + (isSimpleRequest ? 2 : 4);

                // Handle client expectations before waiting for body payload
                if (reqHeaders.contains("EXPECT")) {
                    const size_t lineEnd = pending.find("\r\n");
                    std::string_view reqLine(pending.data(), lineEnd != std::string_view::npos ? lineEnd : pending.size());
                    while (!reqLine.empty() && (reqLine.back() == ' ' || reqLine.back() == '\t'))
                        reqLine.remove_suffix(1);

                    if (!equalsCi(reqHeaders["EXPECT"], "100-continue")) {
                        reject(417);
                        break;
                    }
                    if (reqLine.ends_with("HTTP/1.1") &&
                        contentLength > 0 &&
                        pending.size() - headerSize < contentLength) {
                        static constexpr std::string_view continue100 = "HTTP/1.1 100 Continue\r\n\r\n";
                        if (!sendAll(continue100))
                            throw http::Exception();
                    }
                }
                if (pending.size() - headerSize < contentLength) {
                    const auto bodyStartTime = std::chrono::steady_clock::now();
                    constexpr size_t minBodyRate = 1024; // Minimum 1 KB/s throughput

                    // Compute overall body deadline from keep-alive timeout and payload size
                    const auto bodyDeadline = bodyStartTime +
                        std::chrono::seconds(conf::KEEP_ALIVE_TIMEOUT) +
                        std::chrono::seconds(contentLength / minBodyRate);

                    while (pending.size() - headerSize < contentLength) {
                        const auto now = std::chrono::steady_clock::now();
                        if (now >= bodyDeadline) throw http::Exception();

                        // Enforce minimum receive rate after initial keep-alive grace period
                        const auto elapsed = std::chrono::duration_cast<std::chrono::seconds>(now - bodyStartTime).count();
                        if (elapsed > static_cast<int64_t>(conf::KEEP_ALIVE_TIMEOUT)) {
                            const size_t bytesRead = pending.size() - headerSize;
                            const size_t expectedBytes = static_cast<size_t>(elapsed - static_cast<int64_t>(conf::KEEP_ALIVE_TIMEOUT)) * minBodyRate;
                            if (bytesRead < expectedBytes) throw http::Exception();
                        }

                        const auto remainingMs = std::chrono::duration_cast<std::chrono::milliseconds>(bodyDeadline - now).count();
                        const int stepTimeoutMs = static_cast<int>(std::min<int64_t>(static_cast<int64_t>(conf::KEEP_ALIVE_TIMEOUT) * 1000, remainingMs));
                        if (!readMore(stepTimeoutMs)) throw http::Exception();
                    }
                }

                // Extract exactly one request and retain any pipelined surplus
                const size_t requestSize = headerSize + contentLength;
                const std::string_view raw(pending.data(), requestSize);

                ServerStats::getInstance().recordRequest();

                // Generate the response using the validated request and owned client IP
                RequestFlags flags;
                Request request(reqHeaders, raw, clientIPStr, useTLS, flags);
                util::MetricMethod metricMethod = util::MetricMethod::Other;
                if (conf::IS_METRICS_ENABLED) {
                    metricMethod = util::stringToMetricMethod(request.getMethodStr());
                    util::MetricsRegistry::getInstance().recordRequest(metricMethod);
                }

                if (pending.size() == requestSize)
                    pending.clear();
                else
                    pending.erase(0, requestSize);

                // Enforce rate limiting if enabled
                std::unique_ptr<Response> response = nullptr;
                double retryAfter = 0.0;
                const bool isRateLimited = conf::IS_RATE_LIMIT_ENABLED &&
                    !util::RateLimiter::getInstance().checkAndConsume(clientIPStr, request.isDNT(), retryAfter);

                if (isRateLimited) {
                    response = std::make_unique<Response>(request.getVersion().empty() ? "HTTP/1.1" : request.getVersion());
                    response->setStatus(429);
                    response->setHeader("Retry-After", std::to_string(static_cast<int>(retryAfter)));
                    response->setHeader("Connection", "close");
                    if (request.isMIMEAccepted("text/html"))
                        response->loadBodyFromErrorDoc(429);
                } else if (conf::IS_METRICS_ENABLED && request.getDecodedURI() == conf::METRICS_PATH) {
                    const bool supportedVersion = request.getVersion() == "HTTP/1.1" ||
                        (conf::ENABLE_LEGACY_HTTP && request.getVersion() == "HTTP/1.0");
                    response = std::make_unique<Response>(supportedVersion ? request.getVersion() : "HTTP/1.1");

                    // Enforce CIDR subnet ACLs and match rules
                    bool allowed = false;
                    try {
                        auto peer = conf::parseSanitizedClientIP(clientIPStr);
                        allowed = conf::isMetricsIPAllowed(peer);
                        for (const conf::Match* pMatch : request.getMatchedRules())
                            allowed = allowed && pMatch->getAccessControl()->isIPAccepted(peer);
                    } catch (...) {
                        allowed = false;
                    }

                    // Apply protocol and request checks before exposing telemetry
                    if (!supportedVersion) {
                        response->setStatus(505);
                    } else if (request.has400Error()) {
                        response->setStatus(400);
                    } else if (request.isURITooLong()) {
                        response->setStatus(414);
                    } else if (request.isContentTooLarge()) {
                        response->setStatus(413);
                    } else if (!allowed) {
                        response->setStatus(403);
                    } else if (request.getMethod() != METHOD::GET && request.getMethod() != METHOD::HEAD) {
                        response->setStatus(405);
                        response->setHeader("Allow", "GET, HEAD");
                        if (request.isMIMEAccepted("text/html"))
                            response->loadBodyFromErrorDoc(405);
                    } else {
                        response->setStatus(200);
                        response->setHeader("Content-Type", "text/plain; version=0.0.4; charset=utf-8");
                        std::string metricsBody = util::MetricsRegistry::getInstance().exportPrometheus();
                        if (metricsBody.empty()) response->setStatus(503);
                        response->setBodyStream(std::make_unique<MemoryStream>(std::move(metricsBody)));
                        response->setIdentityAccepted(request.isIdentityAccepted());

                        // Handle compression methods
                        const int compressMethod = request.getCompressMethod(response->getContentType());
                        response->setCompressMethod(compressMethod);
                        if (response->getStatus() == 200 && !request.isIdentityAccepted() && compressMethod == NO_COMPRESS) {
                            response->setStatus(406);
                            response->clearHeader("Content-Encoding");
                            response->setBodyStream(std::make_unique<MemoryStream>(""));
                        }
                    }
                } else {
                    response = genResponse(request);
                }

                // Read Connection as a case-insensitive list without allocating temporary collections
                bool hasClose = isRateLimited, hasKeepAlive = false;
                const auto itConn = reqHeaders.find("CONNECTION");
                if (itConn != reqHeaders.end()) {
                    std::string_view connView = itConn->second;
                    size_t start = 0;
                    while (start < connView.size()) {
                        const size_t comma = connView.find(',', start);
                        std::string_view token = (comma == std::string_view::npos)
                            ? connView.substr(start)
                            : connView.substr(start, comma - start);
                        start = (comma == std::string_view::npos) ? connView.size() : comma + 1;

                        const size_t first = token.find_first_not_of(" \t");
                        if (first != std::string_view::npos) {
                            const size_t last = token.find_last_not_of(" \t");
                            token = token.substr(first, last - first + 1);
                            if (equalsCi(token, "close")) hasClose = true;
                            else if (equalsCi(token, "keep-alive")) hasKeepAlive = true;
                        }
                    }
                }

                // A close option wins over keep-alive, including across repeated headers
                // HTTP/1.1 persists by default; HTTP/1.0 requires explicit keep-alive
                if (requestsLeft > 0) --requestsLeft;
                if (isRateLimited) requestsLeft = 0;
                const bool keepAlive = requestsLeft > 0 && conf::IS_KEEP_ALIVE_ENABLED &&
                    !hasClose &&
                    (request.getVersion() == "HTTP/1.1" ||
                        (request.getVersion() == "HTTP/1.0" && hasKeepAlive));

                // Advertise the remaining request allowance, closing on the final one
                response->setHeader("Connection", keepAlive ? "keep-alive" : "close");
                if (keepAlive)
                    response->setHeader("Keep-Alive", "timeout=" + std::to_string(conf::KEEP_ALIVE_TIMEOUT) +
                        ", max=" + std::to_string(requestsLeft));

                // Send headers and body (HEAD sends headers only)
                setSocketBlocking(client, true);
                const ssize_t status = response->streamBody(request.isMIMEAccepted("text/html"), request.getMethod() == METHOD::HEAD, sendFunc);

                ServerStats::getInstance().recordStatusCode(response->getStatus());
                if (conf::IS_METRICS_ENABLED) {
                    util::MetricsRegistry::getInstance().recordStatus(response->getStatus());
                    util::MetricsRegistry::getInstance().recordHandler(response->getMetricHandler());
                    util::MetricsRegistry::getInstance().recordCompletedRequest(metricMethod, response->getStatus(), response->getMetricHandler());
                }

                double durationSec = 0.0;
                bool durationComputed = false;
                if (conf::IS_METRICS_ENABLED && conf::IS_METRICS_TRACK_LATENCY_ENABLED) {
                    const auto requestEndTime = std::chrono::steady_clock::now();
                    durationSec = std::chrono::duration<double>(requestEndTime - requestStartTime).count();
                    durationComputed = true;
                    util::MetricsRegistry::getInstance().recordRequestDuration(durationSec);
                }

                // Log the final status, including errors detected while preparing the body
                if (!conf::DISABLE_LOGS) {
                    if (conf::ACCESS_LOG_FORMAT == LOG_FORMAT_JSON) {
                        if (!durationComputed) {
                            const auto requestEndTime = std::chrono::steady_clock::now();
                            durationSec = std::chrono::duration<double>(requestEndTime - requestStartTime).count();
                        }
                        const double latencyMs = durationSec * 1000.0;
                        logJsonAccess(request, response->getStatus(), latencyMs, bytesSent);
                    } else {
                        ACCESS_LOG << request.getMethodStr() << ' '
                            << formatClientIP(request.getIPStr(), request.isDNT()) << ' '
                            << SanitizedLogPath{request.getPaths().rawPathFromRequest} << " -- (" << response->getStatus()
                            << ") [" << request.getVersion() << ']' << std::endl;
                    }
                }

                // Do not process queued requests after a failed write or forced closure
                if (!keepAlive || status < 0 || response->shouldCloseConnection()) break;

                // Keep buffered requests on worker and park connections waiting for more bytes
                if (pending.empty() && (!pSSL || !SSL_has_pending(pSSL))) {
                    pConnection->deadline = Clock::now() + std::chrono::seconds(conf::KEEP_ALIVE_TIMEOUT);
                    struct pollfd pfd{static_cast<decltype(pollfd::fd)>(client), 0, 0};
                    // Wait 1 ms for active keep-alive clients before parking socket
                    if (waitForClientData(pfd, 1) == 0 && parkConnection(pConnection)) return;
                }
            }
        } catch (http::Exception&) {
            // Invalid/incomplete request, socket timeout, or shutdown: close this client
        } catch (const std::exception& e) {
            ERROR_LOG << "Request failed: " << e.what() << std::endl;
        } catch (...) {
            ERROR_LOG << "Unknown request failure" << std::endl;
        }

        closeConnection(*pConnection);
    }

    std::unique_ptr<Response> Server::genResponse(Request& request) {
        // Handle different HTTP versions
        std::unique_ptr<Response> pResponse = nullptr;

        if (request.getVersion() == "HTTP/1.1") {
            pResponse = version::handler_1_1::genResponse(request);
        } else if (request.getVersion() == "HTTP/1.0" && conf::ENABLE_LEGACY_HTTP) {
            pResponse = version::handler_1_0::genResponse(request);
        } else if (request.getVersion() == "HTTP/0.9" && conf::ENABLE_LEGACY_HTTP
            && !request.hasExplicitHTTP0_9()) {
            pResponse = version::handler_0_9::genResponse(request);
        } else {
            pResponse = std::unique_ptr<Response>(new Response("HTTP/1.1")); // Default version

            // Handle with HTML if possible
            pResponse->setStatus(505);
            if (request.isMIMEAccepted("text/html"))
                pResponse->loadBodyFromErrorDoc(505);
        }

        // Pass the compression method
        pResponse->setIdentityAccepted(request.isIdentityAccepted());
        const int compressMethod = request.getCompressMethod(pResponse->getContentType());
        pResponse->setCompressMethod(compressMethod);

        bool unacceptableBackendEncoding = false;
        if (pResponse->hasCustomContentEncodingHeader()) {
            const std::string encoding = pResponse->getContentEncoding();
            size_t start = 0;
            do {
                const size_t end = encoding.find(',', start);
                if (!request.acceptsContentCoding(std::string_view(encoding).substr(start, end - start)))
                    unacceptableBackendEncoding = true;
                if (end == std::string::npos) break;
                start = end + 1;
            } while (true);
        }

        if ((unacceptableBackendEncoding || (!request.isIdentityAccepted() && compressMethod == NO_COMPRESS &&
            !pResponse->hasCustomContentEncodingHeader())) &&
            (pResponse->getStatus() == 200 || pResponse->getStatus() == 206)) {
            pResponse->setStatus(406);
            pResponse->clearHeader("Content-Encoding");
            pResponse->setCompressMethod(NO_COMPRESS);
            pResponse->clearHeader("Content-Range");
            pResponse->loadBodyFromErrorDoc(406);
            if (!request.isMIMEAccepted("text/html"))
                pResponse->setBodyStream(std::make_unique<MemoryStream>(""));
        }

        return pResponse;
    }

    void Server::getUsageInfo(size_t& usedThreads, size_t& totalThreads, size_t& pendingConnections) {
        threadPool.getUsageInfo(usedThreads, totalThreads, pendingConnections);
    }

    size_t Server::getActiveClientCount() {
        std::unique_lock lock(clientsMutex);
        return clientSocks.size();
    }

    std::ostream& operator<<(std::ostream& os, const Server& server) {
        os << "IPv" << (server.isIPv4() ? "4" : "6");
        if (server.usesTLS()) os << " w/ TLS";
        return os;
    }

}

#ifdef _WIN32
    #undef close
#endif
