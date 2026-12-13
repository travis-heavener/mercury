#ifndef __HTTP_SERVER_HPP
#define __HTTP_SERVER_HPP

#ifdef _WIN32
    #include "../winheader.hpp"
#else
    #include <arpa/inet.h>
    #include <cerrno>
    #include <fcntl.h>
    #include <netinet/in.h>
    #include <netinet/tcp.h>
    #include <poll.h>
    #include <sys/socket.h>
    #include <unistd.h>
#endif

#include <atomic>
#include <chrono>
#include <memory>
#include <mutex>
#include <shared_mutex>
#include <thread>
#include <vector>

#include "message/request.hpp"
#include "message/response.hpp"
#include "tls/tls.hpp"
#include "../util/system/thread_pool.hpp"

#define SOCKET_UNSET -1

#define SOCKET_FAILURE 1
#define BIND_FAILURE 2
#define LISTEN_FAILURE 3

typedef unsigned short port_t;

// Helper function for binding socket options
#define bindSocketOpt(pServer, sock, family, option, value, logErrors) \
    if (setsockopt(sock, family, option, (const char*)&value, sizeof(int)) < 0) { \
        if (logErrors) \
            ERROR_LOG << "Failed to set socket opt " #option "(" << *pServer << ")." << std::endl; \
        return SOCKET_FAILURE; \
    }

namespace http {

    class BenchmarkTrace;

    class Server : public std::enable_shared_from_this<Server> {
        public:
            Server(const port_t port, const bool useTLS);
            virtual ~Server();
            Server(const Server&) = delete;
            Server& operator=(const Server&) = delete;

            // Overridden by IPv6 servers
            virtual int bindSocket();
            inline virtual bool isIPv4() const { return true; };
            inline bool usesTLS() const { return useTLS; };
            inline port_t getPort() const { return port; };

            int init();
            void acceptLoop();
            void kill();
            std::unique_ptr<Response> genResponse(Request&);
            void getUsageInfo(size_t& usedThreads, size_t& totalThreads, size_t& pendingConnections);
            size_t getActiveClientCount();
        protected:
            // Socket methods
            ssize_t readClientSock(char*, const int, SSL*);
            ssize_t writeClientSock(const int, SSL*, const char*, const size_t);
            int closeSocket(const int);
            int closeClientSocket(const int, SSL*);

            // Request loop helper methods
            void extractClientIP(struct sockaddr_storage&, char*) const;
            ssize_t waitForClientData(struct pollfd&, const int);
            int acceptConnection(struct sockaddr_storage&, socklen_t&);
            bool acceptTLS(SSL*, const int, const int);

            // Client socket tracking methods
            bool trackClient(const int);
            void untrackClient(const int);

            // Protected fields
            const port_t port;
            std::atomic<int> sock{SOCKET_UNSET};
            std::unordered_set<int> clientSocks;

            // For multithreading
            std::shared_mutex clientsMutex;
            ThreadPool threadPool;

            // OpenSSL
            bool useTLS;
            SSL_CTX* pSSL_CTX = nullptr;

            // Used to gracefully close acceptLoop threads
            std::atomic<bool> isExiting{false};

        private:
            using Clock = std::chrono::steady_clock;

            struct Connection {
                int client;
                std::string ip;
                std::shared_ptr<BenchmarkTrace> pTrace;
                std::unique_ptr<SSL, decltype(&SSL_free)> pSSL{nullptr, SSL_free};
                unsigned int requestsLeft;  // Requests remaining on connection
                Clock::time_point deadline{};  // Steady-clock deadline carried across idle handoff
            };

            void handleReqs(const std::shared_ptr<Connection>&);
            void queueConnection(const std::shared_ptr<Connection>&);
            void closeConnection(Connection&);
            bool parkConnection(const std::shared_ptr<Connection>&);
            bool startIdlePoller();
            void pollIdleConnections();
            void wakeIdlePoller();

            std::mutex idleMutex;
            std::vector<std::shared_ptr<Connection>> incomingIdle;
            std::atomic<size_t> parkedCount{0};
            std::thread idleThread;
            int idleWakeSocket = SOCKET_UNSET;
            bool idlePollerFailed = false;
    };

    // For logs
    std::ostream& operator<<(std::ostream& os, const Server& server);

}

#endif
