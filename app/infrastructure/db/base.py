"""
SQLAlchemy declarative base.
"""

from sqlalchemy.orm import DeclarativeBase, declared_attr


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy models."""

    @declared_attr.directive
    def __tablename__(cls) -> str:
        """Generate table name from class name."""
        name = cls.__name__
        if name.endswith("Model"):
            name = name[:-5]
        
        import re
        name = re.sub(r'(?<!^)(?=[A-Z])', '_', name).lower()
        
        return name + "s" if not name.endswith("s") else name


metadata = Base.metadata

# NOTE: Models are NOT imported here to avoid circular imports.
# Models should be imported in the lifespan or wherever they are needed.
# Each model imports Base directly.
