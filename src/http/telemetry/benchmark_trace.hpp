#ifndef __HTTP_BENCHMARK_TRACE_HPP
#define __HTTP_BENCHMARK_TRACE_HPP

#include <algorithm>
#include <chrono>
#include <condition_variable>
#include <cstdio>
#include <cstdlib>
#include <memory>
#include <mutex>
#include <string_view>
#include <thread>
#include <vector>

namespace http {

    class BenchmarkTrace {
        public:
            static bool enabled() {
                static const bool enabled = [] {
                    const char* pValue = std::getenv("MERCURY_BENCHMARK_REQUEST_TRACE");
                    return pValue && std::string_view(pValue) == "1";
                }();
                return enabled;
            }

            static std::shared_ptr<BenchmarkTrace> accept(unsigned int peerPort) {
                auto pTrace = std::make_shared<BenchmarkTrace>(peerPort);
                static Sampler sampler;
                std::lock_guard lock(sampler.mutex);
                sampler.connections.emplace_back(pTrace);
                return pTrace;
            }

            explicit BenchmarkTrace(unsigned int peerPort) : peerPort(peerPort) {}

            void workerStarted() {
                std::lock_guard lock(mutex);
                worker = timestamp();
                advance("read_headers", worker);
            }

            // Record start of idle polling
            void idle() {
                std::lock_guard lock(mutex);
                advance("idle", timestamp());
            }

            // Record handoff from idle polling to worker queue
            void queued() {
                std::lock_guard lock(mutex);
                advance("queued", timestamp());
            }

            void readHeaders() {
                std::lock_guard lock(mutex);
                advance("read_headers", timestamp());
            }

            void headersRead(unsigned long long id) {
                std::lock_guard lock(mutex);
                const auto now = timestamp();
                advance("prepare_response", now);
                requestId = id;
                headers = now;
                firstWrite = firstByte = 0;
            }

            void writingHeaders() {
                std::lock_guard lock(mutex);
                firstWrite = timestamp();
                advance("first_response_write", firstWrite);
            }

            void firstBytesSent() {
                std::lock_guard lock(mutex);
                firstByte = timestamp();
                advance("write_response", firstByte);
            }

            void closed() {
                std::lock_guard lock(mutex);
                print("closed", timestamp());
                reported = true;
            }

        private:
            using Clock = std::chrono::steady_clock;

            // Use wall-clock microseconds to align client and server records
            static long long timestamp() {
                return std::chrono::duration_cast<std::chrono::microseconds>(
                    std::chrono::system_clock::now().time_since_epoch()).count();
            }

            void advance(const char* pNextPhase, long long now) {
                if (reported || Clock::now() - phaseStarted >= std::chrono::milliseconds(250))
                    print("end", now);
                pPhase = pNextPhase;
                phaseStarted = Clock::now();
                phaseTime = now;
                reported = false;
            }

            void sample() {
                std::lock_guard lock(mutex);
                if (!reported && Clock::now() - phaseStarted >= std::chrono::milliseconds(250)) {
                    print("pending", timestamp());
                    reported = true;
                }
            }

            void print(const char* pEvent, long long now) const {
                std::fprintf(stderr,
                    "benchmark_server event=%s phase=%s peer_port=%u last_parsed_request_id=%llu "
                    "at_us=%lld phase_us=%lld accepted_us=%lld worker_us=%lld headers_us=%lld "
                    "first_write_us=%lld first_bytes_sent_us=%lld\n",
                    pEvent, pPhase, peerPort, requestId, now, phaseTime, accepted, worker, headers, firstWrite, firstByte);
                std::fflush(stderr);
            }

            // Sample active stages so blocked calls appear before process teardown
            struct Sampler {
                std::mutex mutex;
                std::vector<std::weak_ptr<BenchmarkTrace>> connections;
                std::condition_variable wake;
                bool stopping = false;
                std::thread thread{[this] {
                    std::unique_lock lock(mutex);
                    while (!wake.wait_for(lock, std::chrono::milliseconds(250), [this] { return stopping; })) {
                        std::erase_if(connections, [](const auto& trace) {
                            if (auto pTrace = trace.lock()) {
                                pTrace->sample();
                                return false;
                            }
                            return true;
                        });
                    }
                }};

                ~Sampler() {
                    {
                        std::lock_guard lock(mutex);
                        stopping = true;
                    }
                    wake.notify_one();
                    thread.join();
                }
            };

            const unsigned int peerPort;
            const long long accepted = timestamp();
            std::mutex mutex;
            const char* pPhase = "queued";
            Clock::time_point phaseStarted = Clock::now();
            long long phaseTime = accepted;
            long long worker = 0, headers = 0, firstWrite = 0, firstByte = 0;
            unsigned long long requestId = 0;
            bool reported = false;
    };
}

#endif
