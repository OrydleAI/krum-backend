"""
Quick validation tests for Phase 3 implementation.
Tests GitHub service, JWT generation, and core logic without full integration.
"""

import jwt
import time
import json
from app.services.github_service import GitHubService, GitHubAuthError

def test_jwt_encode():
    """Test that JWT encoding works with RS256."""
    print("\n[PASS] TEST 1: JWT RS256 encoding")
    
    # Generate a minimal RSA private key for testing
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.backends import default_backend
    
    private_key = rsa.generate_private_key(
        public_exponent=65537,
        key_size=2048,
        backend=default_backend()
    )
    
    pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.TraditionalOpenSSL,
        encryption_algorithm=serialization.NoEncryption()
    ).decode('utf-8')
    
    payload = {
        "iat": int(time.time()) - 60,
        "exp": int(time.time()) + 600,
        "iss": 12345,
    }
    
    token = jwt.encode(payload, pem, algorithm="RS256")
    print(f"  ✓ Generated JWT: {str(token)[:50]}...")
    
    # Verify token structure
    header = jwt.get_unverified_header(token)
    print(f"  ✓ JWT Header: {json.dumps(header, indent=2)}")
    
    # Use public key for verification
    public_key = private_key.public_key()
    public_pem = public_key.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo
    ).decode('utf-8')
    
    decoded = jwt.decode(token, public_pem, algorithms=["RS256"])
    print(f"  ✓ JWT Payload verified: iss={decoded['iss']}")
    

def test_github_auth_error():
    """Test that GitHubAuthError is a proper exception."""
    print("\n✓ TEST 2: GitHubAuthError exception")
    
    try:
        raise GitHubAuthError("Test error message")
    except GitHubAuthError as e:
        print(f"  ✓ Caught GitHubAuthError: {str(e)}")
    except Exception as e:
        print(f"  ✗ FAILED: Expected GitHubAuthError, got {type(e).__name__}")
        raise


def test_github_service_initialization():
    """Test that GitHubService can be initialized."""
    print("\n✓ TEST 3: GitHubService initialization")
    
    try:
        service = GitHubService()
        print(f"  ✓ GitHubService initialized")
        print(f"  ✓ Has settings: {service.settings is not None}")
        print(f"  ✓ Has async client: {service._client is not None}")
    except Exception as e:
        print(f"  ✗ FAILED: {str(e)}")
        raise


def test_github_installation_repo_imports():
    """Test that GitHubInstallationRepository can be imported."""
    print("\n✓ TEST 4: GitHubInstallationRepository imports")
    
    try:
        from app.repositories.github_installation_repository import GitHubInstallationRepository
        print(f"  ✓ GitHubInstallationRepository imported successfully")
    except Exception as e:
        print(f"  ✗ FAILED: {str(e)}")
        raise


def test_config_has_github_fields():
    """Test that Settings class has GitHub configuration fields."""
    print("\n✓ TEST 5: Settings has GitHub fields")
    
    from app.core.config import Settings
    
    # Check that Settings has the expected fields
    settings = Settings()
    
    expected_fields = [
        'github_app_id',
        'github_app_private_key',
        'github_webhook_secret',
        'langgraph_base_url'
    ]
    
    for field in expected_fields:
        if hasattr(settings, field):
            print(f"  ✓ Settings.{field} exists")
        else:
            raise AssertionError(f"Settings.{field} MISSING")


if __name__ == "__main__":
    print("=" * 70)
    print("PHASE 3 IMPLEMENTATION VALIDATION TEST SUITE")
    print("=" * 70)
    
    try:
        test_jwt_encode()
        test_github_auth_error()
        test_github_service_initialization()
        test_github_installation_repo_imports()
        test_config_has_github_fields()
        
        print("\n" + "=" * 70)
        print("✅ ALL TESTS PASSED")
        print("=" * 70)
    except Exception as e:
        print("\n" + "=" * 70)
        print(f"❌ TEST FAILED: {str(e)}")
        print("=" * 70)
        raise
