SHELL := /bin/bash

HOST_ARCH := $(shell uname -m)
LINUX_LIBC := $(shell bash build_tools/tools/linux_libc)
LINUX_PLATFORM := linux-$(LINUX_LIBC)
ifeq ($(HOST_ARCH),aarch64) # arm64
    WIN_PREFIX := aarch64-w64-mingw32
    WIN_CC := $(WIN_PREFIX)-clang
    WIN_CXX := $(WIN_PREFIX)-clang++
    ifeq ($(shell command -v $(WIN_CXX) 2>/dev/null),)
        override LINUX_ONLY := 1
    endif
else # x86_64
    WIN_PREFIX := x86_64-w64-mingw32
    WIN_CC := $(WIN_PREFIX)-gcc
    WIN_CXX := $(WIN_PREFIX)-$(shell if command -v apt >/dev/null 2>&1; then echo g++-posix; else echo g++; fi)
    WIN_RUNTIME_FLAGS := -static-libstdc++ -static-libgcc -lpthread
endif
ifeq ($(LINUX_LIBC),musl)
    ifeq ($(shell command -v $(WIN_CXX) 2>/dev/null),)
        override LINUX_ONLY := 1
    endif
endif
export LINUX_ONLY WIN_PREFIX WIN_CC

.PHONY: clean clean_build all linux windows check_libs check_win_libs \
	libs lib_deps libs_no_deps lib_brotli lib_openssl lib_zlib lib_pugixml lib_zstd \
	release cert

# Libraries
ARTIFACTS_LOCK := libs/artifacts.lock
OPENSSL_DIR := libs/openssl
BROTLI_DIR := libs/brotli
ZLIB_DIR := libs/zlib
ZSTD_DIR := libs/zstd
PUGIXML_DIR := libs/pugixml

STATIC_LIB_DIRS := $(OPENSSL_DIR) $(BROTLI_DIR) $(ZLIB_DIR) $(ZSTD_DIR)
INCLUDE_LINUX := $(addprefix -I,$(addsuffix /$(LINUX_PLATFORM)/include,$(STATIC_LIB_DIRS)) $(PUGIXML_DIR))
INCLUDE_WIN = $(shell find libs -type d \( -name 'include' -o -name 'pugixml' \) | grep -P '(windows/include)|(pugixml)' | sed 's/^/-I/' | tr '\n' ' ')
LIB_LINUX := $(addprefix -L,$(addsuffix /$(LINUX_PLATFORM)/lib,$(STATIC_LIB_DIRS)))
LIB_WIN = $(shell find libs -type d -name 'lib' | grep -P 'windows/lib' | sed 's/^/-L/' | tr '\n' ' ')

# Compiler
CXX ?= g++

# Optional compiler cache wrapper
CCACHE := $(shell command -v ccache 2>/dev/null)
ifneq ($(CCACHE),)
    ifeq ($(findstring ccache,$(CXX)),)
        CXX_CMD := $(CCACHE) $(CXX)
    else
        CXX_CMD := $(CXX)
    endif
    WIN_CXX_CMD := $(CCACHE) $(WIN_CXX)
else
    CXX_CMD := $(CXX)
    WIN_CXX_CMD := $(WIN_CXX)
endif

SRCS := $(shell find src -type f -name "*.cpp") $(wildcard $(PUGIXML_DIR)/*.cpp)

CXX_FLAGS := -Wall -Wextra -Werror
STATIC_FLAGS := -std=c++20
LIB_FLAGS := -lbrotlienc -lbrotlicommon -lz -lssl -lcrypto -lzstd
WIN_FLAGS := -static -lcrypt32 -lws2_32 -lbcrypt -lpsapi -mconsole

# Targets
TARGET_LINUX := bin/mercury$(if $(filter musl,$(LINUX_LIBC)),-musl)
TARGET_WIN := bin/mercury.exe

# Debug mode
DEBUG ?= 0
ifeq ($(DEBUG),1)
    CXX_FLAGS += -g -O0
    BUILD_MODE := debug
else
    CXX_FLAGS += -O3 -fno-strict-aliasing -ffunction-sections -fdata-sections
    LIB_FLAGS += -Wl,--gc-sections -Wl,--strip-all
    BUILD_MODE := release
endif

# Object directories
BUILD_DIR ?= build/$(BUILD_MODE)
OBJ_LINUX_DIR := $(BUILD_DIR)/obj/$(LINUX_PLATFORM)/$(HOST_ARCH)
OBJ_WIN_DIR := $(BUILD_DIR)/obj/windows/$(HOST_ARCH)
TARGET_WIN_ICON := $(OBJ_WIN_DIR)/icon.o

OBJS_LINUX := $(patsubst %.cpp, $(OBJ_LINUX_DIR)/%.o, $(SRCS))
OBJS_WIN := $(patsubst %.cpp, $(OBJ_WIN_DIR)/%.o, $(SRCS))
DEPS_LINUX := $(OBJS_LINUX:.o=.d)
DEPS_WIN := $(OBJS_WIN:.o=.d)

# Recipes
all: linux $(if $(filter 1,$(LINUX_ONLY)),,windows)
linux: check_libs $(TARGET_LINUX)
windows: check_win_libs $(TARGET_WIN)

check_libs:
	@./build_tools/build/validate_libs.sh --q

check_win_libs: check_libs
	@./build_tools/build/validate_libs.sh --q --windows

clean:
	@./build_tools/build/clean.sh

clean_build:
	@rm -rf build bin/mercury bin/mercury-musl bin/mercury.exe
	@echo "✅ Cleaned build artifacts."

###################################################################
############################## LINUX ##############################
###################################################################

$(OBJ_LINUX_DIR)/%.o: %.cpp $(ARTIFACTS_LOCK) | check_libs
	@mkdir -p $(dir $@)
	@$(CXX_CMD) $(STATIC_FLAGS) $(CXX_FLAGS) $(INCLUDE_LINUX) -MMD -MP -c $< -o $@

$(TARGET_LINUX): $(OBJS_LINUX) $(ARTIFACTS_LOCK) | check_libs
	@mkdir -p $(dir $@)
	@$(CXX_CMD) \
		$(OBJS_LINUX) -o $(TARGET_LINUX) \
		$(STATIC_FLAGS) $(CXX_FLAGS) $(LIB_LINUX) $(LIB_FLAGS) \
		-static-libstdc++ -static-libgcc -lpthread
	@echo "✅ Built for Linux."

###################################################################
############################# WINDOWS #############################
###################################################################

$(TARGET_WIN_ICON): src/res/icon.rc src/res/icon.ico | check_win_libs
	@mkdir -p $(dir $@)
	@$(WIN_PREFIX)-windres $< -O coff -o $@

$(OBJ_WIN_DIR)/%.o: %.cpp $(ARTIFACTS_LOCK) | check_win_libs
	@mkdir -p $(dir $@)
	@$(WIN_CXX_CMD) $(STATIC_FLAGS) $(CXX_FLAGS) $(INCLUDE_WIN) -MMD -MP -c $< -o $@

$(TARGET_WIN): $(OBJS_WIN) $(TARGET_WIN_ICON) src/winheader.hpp $(ARTIFACTS_LOCK) | check_win_libs
	@mkdir -p $(dir $@)
	@$(WIN_CXX_CMD) \
		$(OBJS_WIN) $(TARGET_WIN_ICON) -o $(TARGET_WIN) \
		$(STATIC_FLAGS) $(CXX_FLAGS) $(LIB_WIN) $(LIB_FLAGS) $(WIN_RUNTIME_FLAGS) $(WIN_FLAGS)
	@echo "✅ Built for Windows."

ifeq ($(filter clean%,$(MAKECMDGOALS)),)
    -include $(DEPS_LINUX)
    -include $(DEPS_WIN)
endif

###################################################################
############################ LIBRARIES ############################
###################################################################

libs: lib_deps
	@$(MAKE) libs_no_deps
libs_no_deps: lib_brotli lib_openssl lib_zlib lib_pugixml lib_zstd

lib_deps:
	@./build_tools/build/install_deps.sh

lib_brotli:
	@./build_tools/build/lib_brotli.sh

lib_openssl:
	@./build_tools/build/lib_openssl.sh

lib_zlib:
	@./build_tools/build/lib_zlib.sh

lib_pugixml:
	@./build_tools/build/lib_pugixml.sh

lib_zstd:
	@./build_tools/build/lib_zstd.sh

release:
	@./build_tools/build/validate_libs.sh --q
	@./build_tools/release/release.sh $(if $(filter 1,$(SKIP_BUILD)$(NO_BUILD)),--no-build,)

# Runs tests against various Docker images
docker_tests:
	@./docker/run_tests.sh

###################################################################
############################ TLS CERTS ############################
###################################################################

# Create a 365-day self-signed TLS 1.3 cert
cert:
	@mkdir -p conf/ssl
	@openssl req -x509 \
		-newkey rsa:4096 \
		-keyout conf/ssl/key.pem \
		-out conf/ssl/cert.pem \
		-sha256 \
		-days 365 \
		-nodes
