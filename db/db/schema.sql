SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET transaction_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

--
-- Name: update_updated_at_column(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.update_updated_at_column() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$;


SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: account; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.account (
    id integer NOT NULL,
    user_id integer NOT NULL,
    type character varying(255) NOT NULL,
    provider character varying(255) NOT NULL,
    provider_account_id character varying(255) NOT NULL,
    refresh_token text,
    access_token text,
    expires_at integer,
    token_type character varying(255),
    scope character varying(255),
    id_token text,
    session_state character varying(255)
);


--
-- Name: accounts_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.accounts_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: accounts_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.accounts_id_seq OWNED BY public.account.id;


--
-- Name: project_sandboxes; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.project_sandboxes (
    id integer NOT NULL,
    project_id integer NOT NULL,
    sandbox_id character varying(255) NOT NULL,
    sandbox_state character varying(50) DEFAULT 'pending'::character varying NOT NULL,
    daytona_snapshot character varying(255),
    resources jsonb DEFAULT '{"cpu": 2, "disk": 20, "memory": 4}'::jsonb,
    workspace_path character varying(500) DEFAULT '/workspace'::character varying,
    error_message text,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    updated_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    last_accessed_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    auto_stop_minutes integer DEFAULT 60,
    state_checked_at timestamp without time zone,
    failure_count integer DEFAULT 0 NOT NULL,
    last_failure_at timestamp without time zone
);


--
-- Name: TABLE project_sandboxes; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.project_sandboxes IS 'Stores metadata for Daytona sandboxes associated with projects';


--
-- Name: COLUMN project_sandboxes.sandbox_id; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.project_sandboxes.sandbox_id IS 'Daytona sandbox identifier from Daytona API';


--
-- Name: COLUMN project_sandboxes.sandbox_state; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.project_sandboxes.sandbox_state IS 'Current state: pending, starting, running, stopping, stopped, error';


--
-- Name: COLUMN project_sandboxes.resources; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.project_sandboxes.resources IS 'Resource allocation: cpu (cores), memory (GiB), disk (GiB)';


--
-- Name: COLUMN project_sandboxes.workspace_path; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.project_sandboxes.workspace_path IS 'Working directory path in the sandbox';


--
-- Name: COLUMN project_sandboxes.last_accessed_at; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.project_sandboxes.last_accessed_at IS 'Last time user interacted with sandbox (for auto-stop)';


--
-- Name: project_sandboxes_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.project_sandboxes_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: project_sandboxes_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.project_sandboxes_id_seq OWNED BY public.project_sandboxes.id;


--
-- Name: project_threads; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.project_threads (
    id integer NOT NULL,
    project_id integer NOT NULL,
    langgraph_thread_id character varying(255) NOT NULL,
    title character varying(255),
    is_latest boolean DEFAULT false,
    created_at timestamp with time zone DEFAULT now(),
    last_message_at timestamp with time zone DEFAULT now()
);


--
-- Name: project_threads_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.project_threads_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: project_threads_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.project_threads_id_seq OWNED BY public.project_threads.id;


--
-- Name: projects; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.projects (
    id integer NOT NULL,
    user_id integer NOT NULL,
    name character varying(255) NOT NULL,
    description text,
    status character varying(50) DEFAULT 'active'::character varying,
    created_at timestamp with time zone DEFAULT now(),
    updated_at timestamp with time zone DEFAULT now(),
    latest_thread_id character varying(255),
    langgraph_thread_count integer DEFAULT 0,
    sandbox_id character varying(255)
);


--
-- Name: projects_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.projects_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: projects_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.projects_id_seq OWNED BY public.projects.id;


--
-- Name: schema_migrations; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.schema_migrations (
    version character varying NOT NULL
);


--
-- Name: session; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.session (
    id integer NOT NULL,
    session_token character varying(255) NOT NULL,
    user_id integer NOT NULL,
    expires timestamp with time zone NOT NULL
);


--
-- Name: sessions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.sessions_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: sessions_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.sessions_id_seq OWNED BY public.session.id;


--
-- Name: user; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public."user" (
    id integer NOT NULL,
    email character varying(255) NOT NULL,
    name character varying(255),
    password_hash character varying(255),
    email_verified boolean DEFAULT false,
    image character varying(500)
);


--
-- Name: users_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.users_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: users_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.users_id_seq OWNED BY public."user".id;


--
-- Name: verificationToken; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public."verificationToken" (
    identifier character varying(255) NOT NULL,
    token character varying(255) NOT NULL,
    expires timestamp with time zone NOT NULL
);


--
-- Name: account id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.account ALTER COLUMN id SET DEFAULT nextval('public.accounts_id_seq'::regclass);


--
-- Name: project_sandboxes id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_sandboxes ALTER COLUMN id SET DEFAULT nextval('public.project_sandboxes_id_seq'::regclass);


--
-- Name: project_threads id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_threads ALTER COLUMN id SET DEFAULT nextval('public.project_threads_id_seq'::regclass);


--
-- Name: projects id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.projects ALTER COLUMN id SET DEFAULT nextval('public.projects_id_seq'::regclass);


--
-- Name: session id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.session ALTER COLUMN id SET DEFAULT nextval('public.sessions_id_seq'::regclass);


--
-- Name: user id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public."user" ALTER COLUMN id SET DEFAULT nextval('public.users_id_seq'::regclass);


--
-- Name: account accounts_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.account
    ADD CONSTRAINT accounts_pkey PRIMARY KEY (id);


--
-- Name: account accounts_provider_provider_account_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.account
    ADD CONSTRAINT accounts_provider_provider_account_id_key UNIQUE (provider, provider_account_id);


--
-- Name: project_sandboxes project_sandboxes_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_sandboxes
    ADD CONSTRAINT project_sandboxes_pkey PRIMARY KEY (id);


--
-- Name: project_sandboxes project_sandboxes_sandbox_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_sandboxes
    ADD CONSTRAINT project_sandboxes_sandbox_id_key UNIQUE (sandbox_id);


--
-- Name: project_threads project_threads_langgraph_thread_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_threads
    ADD CONSTRAINT project_threads_langgraph_thread_id_key UNIQUE (langgraph_thread_id);


--
-- Name: project_threads project_threads_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_threads
    ADD CONSTRAINT project_threads_pkey PRIMARY KEY (id);


--
-- Name: projects projects_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.projects
    ADD CONSTRAINT projects_pkey PRIMARY KEY (id);


--
-- Name: schema_migrations schema_migrations_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.schema_migrations
    ADD CONSTRAINT schema_migrations_pkey PRIMARY KEY (version);


--
-- Name: session sessions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.session
    ADD CONSTRAINT sessions_pkey PRIMARY KEY (id);


--
-- Name: session sessions_session_token_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.session
    ADD CONSTRAINT sessions_session_token_key UNIQUE (session_token);


--
-- Name: project_sandboxes unique_project_sandbox; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_sandboxes
    ADD CONSTRAINT unique_project_sandbox UNIQUE (project_id);


--
-- Name: user users_email_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public."user"
    ADD CONSTRAINT users_email_key UNIQUE (email);


--
-- Name: user users_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public."user"
    ADD CONSTRAINT users_pkey PRIMARY KEY (id);


--
-- Name: verificationToken verification_tokens_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public."verificationToken"
    ADD CONSTRAINT verification_tokens_pkey PRIMARY KEY (identifier, token);


--
-- Name: idx_accounts_provider; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_accounts_provider ON public.account USING btree (provider, provider_account_id);


--
-- Name: idx_accounts_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_accounts_user_id ON public.account USING btree (user_id);


--
-- Name: idx_project_sandboxes_project_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_project_sandboxes_project_id ON public.project_sandboxes USING btree (project_id);


--
-- Name: idx_project_sandboxes_sandbox_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_project_sandboxes_sandbox_id ON public.project_sandboxes USING btree (sandbox_id);


--
-- Name: idx_project_sandboxes_state; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_project_sandboxes_state ON public.project_sandboxes USING btree (sandbox_state);


--
-- Name: idx_project_threads_langgraph_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_project_threads_langgraph_id ON public.project_threads USING btree (langgraph_thread_id);


--
-- Name: idx_project_threads_latest; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_project_threads_latest ON public.project_threads USING btree (project_id, is_latest);


--
-- Name: idx_project_threads_project_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_project_threads_project_id ON public.project_threads USING btree (project_id);


--
-- Name: idx_projects_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_projects_user_id ON public.projects USING btree (user_id);


--
-- Name: idx_sessions_session_token; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_sessions_session_token ON public.session USING btree (session_token);


--
-- Name: idx_sessions_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_sessions_user_id ON public.session USING btree (user_id);


--
-- Name: idx_users_email; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_users_email ON public."user" USING btree (email);


--
-- Name: projects update_projects_updated_at; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER update_projects_updated_at BEFORE UPDATE ON public.projects FOR EACH ROW EXECUTE FUNCTION public.update_updated_at_column();


--
-- Name: account accounts_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.account
    ADD CONSTRAINT accounts_user_id_fkey FOREIGN KEY (user_id) REFERENCES public."user"(id) ON DELETE CASCADE;


--
-- Name: projects fk_projects_sandbox; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.projects
    ADD CONSTRAINT fk_projects_sandbox FOREIGN KEY (sandbox_id) REFERENCES public.project_sandboxes(sandbox_id);


--
-- Name: project_sandboxes project_sandboxes_project_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_sandboxes
    ADD CONSTRAINT project_sandboxes_project_id_fkey FOREIGN KEY (project_id) REFERENCES public.projects(id) ON DELETE CASCADE;


--
-- Name: project_threads project_threads_project_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_threads
    ADD CONSTRAINT project_threads_project_id_fkey FOREIGN KEY (project_id) REFERENCES public.projects(id) ON DELETE CASCADE;


--
-- Name: projects projects_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.projects
    ADD CONSTRAINT projects_user_id_fkey FOREIGN KEY (user_id) REFERENCES public."user"(id) ON DELETE CASCADE;


--
-- Name: session sessions_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.session
    ADD CONSTRAINT sessions_user_id_fkey FOREIGN KEY (user_id) REFERENCES public."user"(id) ON DELETE CASCADE;


--
-- PostgreSQL database dump complete
--


--
-- Dbmate schema migrations
--

INSERT INTO public.schema_migrations (version) VALUES
    ('20250912230522'),
    ('20250913001119'),
    ('20250913001832'),
    ('20250913002908'),
    ('20250917092008'),
    ('20250917093239'),
    ('20251010224658'),
    ('20260203080733');
