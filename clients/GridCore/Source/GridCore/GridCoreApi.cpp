#include "GridCoreApi.h"

#include "Dom/JsonObject.h"
#include "HttpModule.h"
#include "Interfaces/IHttpRequest.h"
#include "Interfaces/IHttpResponse.h"
#include "Policies/CondensedJsonPrintPolicy.h"
#include "Serialization/JsonReader.h"
#include "Serialization/JsonSerializer.h"
#include "Serialization/JsonWriter.h"

namespace
{
	TSharedRef<IHttpRequest, ESPMode::ThreadSafe> MakeRequest(
		const FString& Verb,
		const FString& Url,
		const FString& Token,
		const FString& Accept)
	{
		TSharedRef<IHttpRequest, ESPMode::ThreadSafe> Request = FHttpModule::Get().CreateRequest();
		Request->SetURL(Url);
		Request->SetVerb(Verb);
		Request->SetHeader(TEXT("User-Agent"), TEXT("GRID-Core-Unreal/1.0"));
		if (!Accept.IsEmpty())
		{
			Request->SetHeader(TEXT("Accept"), Accept);
		}
		if (!Token.IsEmpty())
		{
			Request->SetHeader(TEXT("Authorization"), FString::Printf(TEXT("Bearer %s"), *Token));
		}
		return Request;
	}

	TSharedPtr<FJsonObject> ParseJsonObject(const FString& Body)
	{
		TSharedPtr<FJsonObject> Object;
		if (Body.IsEmpty())
		{
			return nullptr;
		}
		TSharedRef<TJsonReader<>> Reader = TJsonReaderFactory<>::Create(Body);
		if (!FJsonSerializer::Deserialize(Reader, Object) || !Object.IsValid())
		{
			return nullptr;
		}
		return Object;
	}

	FString SerializeJsonObject(const TSharedRef<FJsonObject>& Object)
	{
		FString Output;
		TSharedRef<TJsonWriter<TCHAR, TCondensedJsonPrintPolicy<TCHAR>>> Writer =
			TJsonWriterFactory<TCHAR, TCondensedJsonPrintPolicy<TCHAR>>::Create(&Output);
		FJsonSerializer::Serialize(Object, Writer);
		return Output;
	}

	FString ExtractServerError(const FString& Body, const FString& Fallback)
	{
		if (const TSharedPtr<FJsonObject> Object = ParseJsonObject(Body))
		{
			FString Error;
			if (Object->TryGetStringField(TEXT("error"), Error) && !Error.IsEmpty())
			{
				return Error;
			}
			if (Object->TryGetStringField(TEXT("message"), Error) && !Error.IsEmpty())
			{
				return Error;
			}
		}
		if (!Fallback.IsEmpty())
		{
			return Fallback;
		}
		const FString Trimmed = Body.Left(240).TrimStartAndEnd();
		return Trimmed.IsEmpty() ? TEXT("request failed") : Trimmed;
	}

	FString UnauthorizedMessage()
	{
		return TEXT("Unauthorized - connect with a GRID pairing code or API token.");
	}

	FString UnreachableMessage(const FString& Host)
	{
		return FString::Printf(TEXT("GRID host unreachable at %s. Start GRID Desktop/API host, then Connect."), *Host);
	}
}

FString FGridCoreApi::NormalizeHost(const FString& InHost)
{
	FString Host = InHost.TrimStartAndEnd();
	if (Host.IsEmpty())
	{
		Host = TEXT("http://127.0.0.1:8771");
	}
	if (!Host.StartsWith(TEXT("http://")) && !Host.StartsWith(TEXT("https://")))
	{
		Host = TEXT("http://") + Host;
	}
	while (Host.EndsWith(TEXT("/")))
	{
		Host.LeftChopInline(1);
	}
	return Host;
}

void FGridCoreApi::CheckHealth(
	const FString& Host,
	const FString& Token,
	TFunction<void(const FGridCoreHealth&)> OnDone)
{
	TSharedRef<IHttpRequest, ESPMode::ThreadSafe> Request =
		MakeRequest(TEXT("GET"), Host + TEXT("/api/v1/health"), Token, TEXT("application/json"));
	Request->SetTimeout(10.0f);
	Request->OnProcessRequestComplete().BindLambda(
		[Host, OnDone = MoveTemp(OnDone)](
			FHttpRequestPtr Request,
			FHttpResponsePtr Response,
			bool bConnectedSuccessfully) mutable
		{
			FGridCoreHealth Health;
			if (!bConnectedSuccessfully || !Response.IsValid())
			{
				Health.Error = UnreachableMessage(Host);
				if (OnDone)
				{
					OnDone(Health);
				}
				return;
			}
			const int32 Code = Response->GetResponseCode();
			if (Code == 401)
			{
				Health.Error = UnauthorizedMessage();
			}
			else if (Code < 200 || Code >= 300)
			{
				Health.Error = ExtractServerError(Response->GetContentAsString(), FString::Printf(TEXT("Host returned HTTP %d"), Code));
			}
			else if (const TSharedPtr<FJsonObject> Object = ParseJsonObject(Response->GetContentAsString()))
			{
				Health.bOk = true;
				Object->TryGetStringField(TEXT("model"), Health.Model);
				Object->TryGetStringField(TEXT("backend"), Health.Backend);
				Object->TryGetStringField(TEXT("version"), Health.Version);
				Object->TryGetStringField(TEXT("protocol"), Health.Protocol);
			}
			else
			{
				Health.Error = TEXT("Host health response was not valid JSON.");
			}
			if (OnDone)
			{
				OnDone(Health);
			}
		});
	Request->ProcessRequest();
}

void FGridCoreApi::PairWithCode(
	const FString& Host,
	const FString& Code,
	TFunction<void(bool bOk, const FString& Token, const FString& Error)> OnDone)
{
	TSharedRef<FJsonObject> Body = MakeShared<FJsonObject>();
	Body->SetStringField(TEXT("code"), Code);
	TSharedRef<IHttpRequest, ESPMode::ThreadSafe> Request =
		MakeRequest(TEXT("POST"), Host + TEXT("/api/v1/pair"), FString(), TEXT("application/json"));
	Request->SetHeader(TEXT("Content-Type"), TEXT("application/json"));
	Request->SetContentAsString(SerializeJsonObject(Body));
	Request->SetTimeout(10.0f);
	Request->OnProcessRequestComplete().BindLambda(
		[Host, OnDone = MoveTemp(OnDone)](
			FHttpRequestPtr Request,
			FHttpResponsePtr Response,
			bool bConnectedSuccessfully) mutable
		{
			if (!bConnectedSuccessfully || !Response.IsValid())
			{
				if (OnDone)
				{
					OnDone(false, FString(), UnreachableMessage(Host));
				}
				return;
			}
			const int32 Status = Response->GetResponseCode();
			const FString ResponseBody = Response->GetContentAsString();
			if (Status >= 200 && Status < 300)
			{
				const TSharedPtr<FJsonObject> Object = ParseJsonObject(ResponseBody);
				FString Token;
				if (Object.IsValid() && Object->TryGetStringField(TEXT("token"), Token) && !Token.IsEmpty())
				{
					if (OnDone)
					{
						OnDone(true, Token, FString());
					}
					return;
				}
				if (OnDone)
				{
					OnDone(false, FString(), TEXT("Pairing response did not include a token."));
				}
				return;
			}
			if (OnDone)
			{
				OnDone(false, FString(), ExtractServerError(ResponseBody, FString::Printf(TEXT("Pairing failed (HTTP %d)"), Status)));
			}
		});
	Request->ProcessRequest();
}

void FGridCoreApi::GetPairCode(
	const FString& Host,
	const FString& Token,
	TFunction<void(const FString& Code)> OnDone)
{
	TSharedRef<IHttpRequest, ESPMode::ThreadSafe> Request =
		MakeRequest(TEXT("GET"), Host + TEXT("/api/v1/pair/code"), Token, TEXT("application/json"));
	Request->SetTimeout(10.0f);
	Request->OnProcessRequestComplete().BindLambda(
		[OnDone = MoveTemp(OnDone)](
			FHttpRequestPtr Request,
			FHttpResponsePtr Response,
			bool bConnectedSuccessfully) mutable
		{
			FString Code;
			if (bConnectedSuccessfully && Response.IsValid() && Response->GetResponseCode() == 200)
			{
				if (const TSharedPtr<FJsonObject> Object = ParseJsonObject(Response->GetContentAsString()))
				{
					Object->TryGetStringField(TEXT("code"), Code);
				}
			}
			if (OnDone)
			{
				OnDone(Code);
			}
		});
	Request->ProcessRequest();
}

void FGridCoreApi::SendPrompt(
	const FString& Host,
	const FString& Token,
	const FString& ThreadId,
	const FString& RunId,
	const FString& Prompt,
	TFunction<void(bool bOk, const FString& Text, const FString& Error)> OnDone)
{
	TSharedRef<FJsonObject> Message = MakeShared<FJsonObject>();
	Message->SetStringField(TEXT("id"), TEXT("msg-") + RunId);
	Message->SetStringField(TEXT("role"), TEXT("user"));
	Message->SetStringField(TEXT("content"), Prompt);
	TArray<TSharedPtr<FJsonValue>> Messages;
	Messages.Add(MakeShared<FJsonValueObject>(Message));

	TSharedRef<FJsonObject> Body = MakeShared<FJsonObject>();
	Body->SetStringField(TEXT("threadId"), ThreadId);
	Body->SetStringField(TEXT("runId"), RunId);
	Body->SetArrayField(TEXT("messages"), Messages);

	TSharedRef<IHttpRequest, ESPMode::ThreadSafe> Request = MakeRequest(
		TEXT("POST"),
		Host + TEXT("/api/v1/agent"),
		Token,
		TEXT("text/event-stream"));
	Request->SetHeader(TEXT("Content-Type"), TEXT("application/json"));
	Request->SetHeader(TEXT("X-Grid-Client"), TEXT("unreal-core"));
	Request->SetContentAsString(SerializeJsonObject(Body));
	Request->SetTimeout(300.0f);
	Request->OnProcessRequestComplete().BindLambda(
		[Host, OnDone = MoveTemp(OnDone)](
			FHttpRequestPtr Request,
			FHttpResponsePtr Response,
			bool bConnectedSuccessfully) mutable
		{
			if (!bConnectedSuccessfully || !Response.IsValid())
			{
				if (OnDone)
				{
					OnDone(false, FString(), UnreachableMessage(Host));
				}
				return;
			}
			const int32 Status = Response->GetResponseCode();
			const FString ResponseBody = Response->GetContentAsString();
			if (Status == 401)
			{
				if (OnDone)
				{
					OnDone(false, FString(), UnauthorizedMessage());
				}
				return;
			}
			if (Status < 200 || Status >= 300)
			{
				if (OnDone)
				{
					OnDone(false, FString(), ExtractServerError(ResponseBody, FString::Printf(TEXT("GRID run failed (HTTP %d)"), Status)));
				}
				return;
			}

			FString AssistantText;
			FString Error;
			TArray<FString> Lines;
			ResponseBody.ParseIntoArrayLines(Lines, false);
			for (FString Line : Lines)
			{
				Line.TrimStartAndEndInline();
				if (!Line.StartsWith(TEXT("data:")))
				{
					continue;
				}
				const FString JsonText = Line.Mid(5).TrimStartAndEnd();
				const TSharedPtr<FJsonObject> Event = ParseJsonObject(JsonText);
				if (!Event.IsValid())
				{
					continue;
				}
				FString EventType;
				Event->TryGetStringField(TEXT("type"), EventType);
				if (EventType == TEXT("TEXT_MESSAGE_CONTENT"))
				{
					FString Delta;
					if (Event->TryGetStringField(TEXT("delta"), Delta))
					{
						AssistantText += Delta;
					}
				}
				else if (EventType == TEXT("RUN_ERROR"))
				{
					FString Message;
					if (!Event->TryGetStringField(TEXT("message"), Message))
					{
						Event->TryGetStringField(TEXT("error"), Message);
					}
					Error = Message.IsEmpty() ? TEXT("GRID run failed.") : Message;
				}
			}
			if (Error.IsEmpty() && AssistantText.IsEmpty())
			{
				Error = TEXT("GRID finished with an empty reply.");
			}
			AssistantText = AssistantText.TrimStartAndEnd();
			if (OnDone)
			{
				OnDone(Error.IsEmpty(), AssistantText, Error);
			}
		});
	Request->ProcessRequest();
}

void FGridCoreApi::RunCommand(
	const FString& Host,
	const FString& Token,
	const FString& Command,
	TFunction<void(bool bOk, const FString& Output, const FString& Error)> OnDone)
{
	TSharedRef<FJsonObject> Body = MakeShared<FJsonObject>();
	Body->SetStringField(TEXT("command"), Command);
	TSharedRef<IHttpRequest, ESPMode::ThreadSafe> Request =
		MakeRequest(TEXT("POST"), Host + TEXT("/api/v1/command"), Token, TEXT("application/json"));
	Request->SetHeader(TEXT("Content-Type"), TEXT("application/json"));
	Request->SetContentAsString(SerializeJsonObject(Body));
	Request->SetTimeout(180.0f);
	Request->OnProcessRequestComplete().BindLambda(
		[Host, OnDone = MoveTemp(OnDone)](
			FHttpRequestPtr Request,
			FHttpResponsePtr Response,
			bool bConnectedSuccessfully) mutable
		{
			if (!bConnectedSuccessfully || !Response.IsValid())
			{
				if (OnDone)
				{
					OnDone(false, FString(), UnreachableMessage(Host));
				}
				return;
			}
			const int32 Status = Response->GetResponseCode();
			const FString ResponseBody = Response->GetContentAsString();
			const TSharedPtr<FJsonObject> Object = ParseJsonObject(ResponseBody);
			if (Status == 401)
			{
				if (OnDone)
				{
					OnDone(false, FString(), UnauthorizedMessage());
				}
				return;
			}
			if (Status >= 200 && Status < 300 && Object.IsValid())
			{
				FString Output;
				Object->TryGetStringField(TEXT("output"), Output);
				if (OnDone)
				{
					OnDone(true, Output, FString());
				}
				return;
			}
			if (OnDone)
			{
				OnDone(false, FString(), ExtractServerError(ResponseBody, FString::Printf(TEXT("Command failed (HTTP %d)"), Status)));
			}
		});
	Request->ProcessRequest();
}
