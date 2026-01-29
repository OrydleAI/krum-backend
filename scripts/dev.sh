#!/bin/bash

# Development script for KRUM Backend
# Provides common development commands

set -e

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

function print_info() {
    echo -e "${GREEN}[INFO]${NC} $1"
}

function print_error() {
    echo -e "${RED}[ERROR]${NC} $1"
}

function print_warning() {
    echo -e "${YELLOW}[WARNING]${NC} $1"
}

# Help text
function show_help() {
    cat << EOF
KRUM Backend Development Script

Usage: ./scripts/dev.sh [command]

Commands:
    install         Install dependencies
    run             Run development server
    test            Run tests
    test-cov        Run tests with coverage
    format          Format code with black
    lint            Lint code with ruff
    typecheck       Run type checking with mypy
    db-up           Run database migrations
    db-down         Rollback last migration
    db-new NAME     Create new migration
    db-status       Check migration status
    clean           Clean temporary files
    help            Show this help message

Examples:
    ./scripts/dev.sh install
    ./scripts/dev.sh run
    ./scripts/dev.sh db-new create_users_table
    ./scripts/dev.sh test
EOF
}

# Install dependencies
function install_deps() {
    print_info "Installing dependencies..."
    pip install -e ".[dev]"
    print_info "Dependencies installed!"
}

# Run development server
function run_server() {
    print_info "Starting development server..."
    uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
}

# Run tests
function run_tests() {
    print_info "Running tests..."
    pytest
}

# Run tests with coverage
function run_tests_coverage() {
    print_info "Running tests with coverage..."
    pytest --cov=app --cov-report=html --cov-report=term
    print_info "Coverage report generated in htmlcov/"
}

# Format code
function format_code() {
    print_info "Formatting code with black..."
    black app/
    print_info "Code formatted!"
}

# Lint code
function lint_code() {
    print_info "Linting code with ruff..."
    ruff check app/
}

# Type checking
function typecheck() {
    print_info "Running type checks with mypy..."
    mypy app/
}

# Database migrations
function db_up() {
    print_info "Running database migrations..."
    cd db && dbmate up && cd ..
    print_info "Migrations applied!"
}

function db_down() {
    print_info "Rolling back last migration..."
    cd db && dbmate down && cd ..
    print_info "Migration rolled back!"
}

function db_new() {
    if [ -z "$1" ]; then
        print_error "Migration name required!"
        echo "Usage: ./scripts/dev.sh db-new migration_name"
        exit 1
    fi
    print_info "Creating new migration: $1"
    cd db && dbmate new "$1" && cd ..
    print_info "Migration created!"
}

function db_status() {
    print_info "Checking migration status..."
    cd db && dbmate status && cd ..
}

# Clean temporary files
function clean() {
    print_info "Cleaning temporary files..."
    find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
    find . -type d -name "*.egg-info" -exec rm -rf {} + 2>/dev/null || true
    find . -type d -name ".pytest_cache" -exec rm -rf {} + 2>/dev/null || true
    find . -type d -name ".mypy_cache" -exec rm -rf {} + 2>/dev/null || true
    find . -type d -name ".ruff_cache" -exec rm -rf {} + 2>/dev/null || true
    find . -type f -name "*.pyc" -delete 2>/dev/null || true
    rm -rf htmlcov/ .coverage 2>/dev/null || true
    print_info "Cleanup complete!"
}

# Main script logic
case "$1" in
    install)
        install_deps
        ;;
    run)
        run_server
        ;;
    test)
        run_tests
        ;;
    test-cov)
        run_tests_coverage
        ;;
    format)
        format_code
        ;;
    lint)
        lint_code
        ;;
    typecheck)
        typecheck
        ;;
    db-up)
        db_up
        ;;
    db-down)
        db_down
        ;;
    db-new)
        db_new "$2"
        ;;
    db-status)
        db_status
        ;;
    clean)
        clean
        ;;
    help|"")
        show_help
        ;;
    *)
        print_error "Unknown command: $1"
        echo ""
        show_help
        exit 1
        ;;
esac
